from pathlib import Path
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for
from app.core.access_control import pode_editar

from app.wiki.repository import WikiRepository
from app.wiki.service import WikiService


wiki_bp = Blueprint("wiki", __name__, url_prefix="/wiki")


@wiki_bp.route("/")
def index():
    busca = (request.args.get("q") or "").strip()[:180]
    leituras_pendentes = WikiRepository.leituras_pendentes_usuario(session.get("usuario_id"))
    perfil = (session.get("usuario_perfil") or "").upper()
    departamentos_geridos = WikiRepository.departamentos_geridos_usuario(session.get("usuario_id"))
    pode_ver_acompanhamento = perfil in {"ADMIN", "DIRETORIA", "ADMINISTRATIVO_GESTOR"} or bool(departamentos_geridos)
    return render_template(
        "wiki/index.html",
        artigos=WikiRepository.artigos_publicados(busca),
        departamentos=WikiRepository.departamentos(),
        categorias=WikiRepository.categorias(),
        resumo=WikiRepository.dashboard_resumo(),
        mais_acessados=WikiRepository.artigos_mais_acessados(),
        leituras_pendentes_total=len(leituras_pendentes),
        pode_ver_acompanhamento=pode_ver_acompanhamento,
        busca=busca,
        page_title="Portal O3Cloud Wiki",
        page_description="Consulte artigos internos aprovados, encontre conteúdos por departamento e acompanhe suas leituras e trilhas.",
        page_icon="bi-journal-richtext",
    )


@wiki_bp.route("/ajuda")
def ajuda():
    itens_ajuda = [
        ("Painel e artigos", "bi-house-door", "Pesquise e leia artigos publicados. O painel também mostra os conteúdos mais consultados e, para quem pode editar, os totais de publicação, rascunhos, revisões e revisões atrasadas.", "wiki.index"),
        ("Departamentos", "bi-diagram-3", "Consulte a estrutura de áreas da Wiki, seus gestores, substitutos, membros e artigos relacionados. Pessoas com edição podem manter esses vínculos.", "wiki.departamentos"),
        ("Matriz RACI", "bi-diagram-3-fill", "Veja quem executa (R), responde pela decisão (A), é consultado (C) ou informado (I) em cada atividade. A matriz registra responsabilidades entre departamentos.", "wiki.responsabilidades"),
        ("Onboarding", "bi-signpost-split", "Encontre trilhas de integração organizadas em etapas e acompanhe seu progresso; conclua cada etapa após realizá-la.", "wiki.trilhas"),
        ("Categorias", "bi-tags", "Organize artigos por assunto para facilitar a navegação e a busca na Wiki.", "wiki.categorias"),
        ("Meus favoritos", "bi-bookmark-star", "Acesse rapidamente os artigos que você marcou para consultar depois.", "wiki.favoritos"),
        ("Leituras pendentes", "bi-journal-check", "Consulte documentos que exigem confirmação de leitura e registre sua ciência após ler a versão indicada.", "wiki.minhas_leituras"),
        ("Gestão da Wiki", "bi-gear", "Área de trabalho editorial: crie rascunhos, envie versões para revisão, acompanhe sugestões, aprove e publique documentos conforme seu acesso.", "wiki.gestao"),
        ("Artigos e histórico", "bi-file-earmark-text", "Cada artigo mantém versões e histórico. Abra um artigo para ler seu conteúdo, anexos e informações de revisão.", None),
    ]
    if not pode_editar("wiki"):
        itens_ajuda = [item for item in itens_ajuda if item[0] != "Gestão da Wiki"]
    return render_template(
        "wiki/ajuda.html", itens_ajuda=itens_ajuda,
        page_title="Ajuda da O3Cloud Wiki", page_icon="bi-question-circle",
        page_description="Um mapa rápido do portal e das funções disponíveis.",
    )


@wiki_bp.route("/departamentos", methods=["GET", "POST"])
def departamentos():
    if request.method == "POST":
        try:
            WikiService.criar_departamento(
                request.form, session.get("usuario_email") or "sistema", session.get("usuario_id")
            )
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível salvar o departamento.", "danger")
        else:
            flash("Departamento da Wiki cadastrado.", "success")
            return redirect(url_for("wiki.departamentos"))
    return render_template("wiki/departamentos.html", departamentos=WikiRepository.departamentos(incluir_inativos=pode_editar("wiki")), usuarios=WikiRepository.usuarios_ativos(),
                           page_title="Departamentos da Wiki", page_icon="bi-diagram-3",
                           page_description="Consulte áreas, gestores, substitutos, integrantes e conteúdos relacionados.")


@wiki_bp.route("/departamentos/<int:department_id>")
def visualizar_departamento(department_id):
    pode_editar_departamentos = pode_editar("wiki")
    departamento = next(
        (item for item in WikiRepository.departamentos(incluir_inativos=pode_editar_departamentos)
         if int(item["id"]) == department_id),
        None,
    )
    if not departamento:
        abort(404)
    return render_template(
        "wiki/departamento.html", departamento=departamento,
        membros=WikiRepository.membros_departamento_detalhe(department_id),
        page_title=departamento["nome"], page_icon="bi-diagram-3",
        page_description="Informações, responsáveis e integrantes deste departamento.",
    )


@wiki_bp.route("/departamentos/<int:department_id>/editar", methods=["GET", "POST"])
def editar_departamento(department_id):
    if not pode_editar("wiki"):
        abort(403)
    departamento = WikiRepository.buscar_departamento(department_id)
    if not departamento:
        abort(404)
    if request.method == "POST":
        try:
            WikiService.atualizar_departamento(
                department_id, request.form, session.get("usuario_email") or "sistema", session.get("usuario_id")
            )
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível atualizar o departamento.", "danger")
        else:
            flash("Departamento atualizado. O histórico e os artigos relacionados foram preservados.", "success")
            return redirect(url_for("wiki.departamentos"))
    selecionados = {int(item["user_id"]) for item in WikiRepository.membros_departamento(department_id)}
    return render_template(
        "wiki/departamentos.html", departamentos=WikiRepository.departamentos(incluir_inativos=True),
        usuarios=WikiRepository.usuarios_ativos(), departamento_edicao=departamento,
        membros_selecionados=selecionados, page_title=f"Editar departamento · {departamento['nome']}",
        page_icon="bi-diagram-3", page_description="Mantenha os responsáveis, integrantes e informações de referência deste departamento.",
    )


@wiki_bp.route("/departamentos/<int:department_id>/excluir", methods=["POST"])
def excluir_departamento(department_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.excluir_departamento(department_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "warning")
    except Exception:
        flash("Não foi possível excluir o departamento.", "danger")
    else:
        flash("Departamento excluído.", "success")
    return redirect(url_for("wiki.departamentos"))


@wiki_bp.route("/categorias", methods=["GET", "POST"])
def categorias():
    if request.method == "POST":
        try:
            WikiService.criar_categoria(request.form, session.get("usuario_email") or "sistema")
        except ValueError as erro:
            flash(str(erro), "danger")
        else:
            flash("Categoria cadastrada.", "success")
            return redirect(url_for("wiki.categorias"))
    return render_template("wiki/categorias.html", categorias=WikiRepository.categorias(),
                           page_title="Categorias da Wiki", page_icon="bi-tags",
                           page_description="As categorias organizam os artigos por assunto e ajudam a encontrar o conteúdo certo.")


@wiki_bp.route("/categorias/<int:category_id>/editar", methods=["GET", "POST"])
def editar_categoria(category_id):
    if not pode_editar("wiki"):
        abort(403)
    categoria = WikiRepository.buscar_categoria(category_id)
    if not categoria or not categoria.get("ativo"):
        abort(404)
    if request.method == "POST":
        try:
            WikiService.atualizar_categoria(category_id, request.form, session.get("usuario_id"))
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível atualizar a categoria.", "danger")
        else:
            flash("Categoria atualizada.", "success")
            return redirect(url_for("wiki.categorias"))
    return render_template("wiki/categorias.html", categorias=WikiRepository.categorias(), categoria_edicao=categoria,
                           page_title=f"Editar categoria · {categoria['nome']}", page_icon="bi-tags",
                           page_description="Atualize o nome, identificador ou descrição da categoria.")


@wiki_bp.route("/categorias/<int:category_id>/excluir", methods=["POST"])
def excluir_categoria(category_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.excluir_categoria(category_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "warning")
    except Exception:
        flash("Não foi possível excluir a categoria.", "danger")
    else:
        flash("Categoria excluída.", "success")
    return redirect(url_for("wiki.categorias"))


@wiki_bp.route("/gestao")
def gestao():
    if not pode_editar("wiki"):
        abort(403)
    return render_template("wiki/gestao.html", artigos=WikiRepository.lista_artigos_gestao(), sugestoes=WikiRepository.listar_sugestoes(),
                           page_title="Gestão da Wiki", page_icon="bi-gear")


@wiki_bp.route("/artigos/novo", methods=["GET", "POST"])
def novo_artigo():
    if not pode_editar("wiki"):
        abort(403)
    contexto = {"departamentos": WikiRepository.departamentos(), "categorias": WikiRepository.categorias(),
                "artigo": request.form if request.method == "POST" else {}, "versao": None}
    if request.method == "POST":
        try:
            artigo_id, _ = WikiService.criar_artigo(request.form, session.get("usuario_id"), session.get("usuario_email"))
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível criar o rascunho. Verifique os campos e tente novamente.", "danger")
        else:
            flash("Rascunho criado. Envie-o para revisão quando estiver pronto.", "success")
            return redirect(url_for("wiki.gestao"))
    return render_template("wiki/artigo_form.html", **contexto, page_title="Novo artigo", page_icon="bi-file-earmark-plus")


@wiki_bp.route("/artigos/<int:article_id>")
def visualizar_artigo(article_id):
    artigo = WikiRepository.buscar_artigo_publicado(article_id)
    if not artigo:
        abort(404)
    WikiRepository.registrar_visualizacao(article_id, session.get("usuario_id"))
    return render_template("wiki/artigo.html", artigo=artigo,
                           anexos=WikiRepository.anexos_versao(artigo["version_id"]),
                           leitura=WikiRepository.leitura_usuario(artigo["version_id"], session.get("usuario_id")),
                           departamentos=WikiRepository.departamentos(), pode_editar_wiki=pode_editar("wiki"),
                           favorito=WikiRepository.usuario_favoritou(session.get("usuario_id"), article_id),
                           page_title=artigo["titulo"], page_icon="bi-file-earmark-text")


@wiki_bp.route("/artigos/<int:article_id>/versoes")
def historico_versoes(article_id):
    artigo = WikiRepository.buscar_artigo_publicado(article_id)
    if not artigo:
        abort(404)
    return render_template("wiki/versoes.html", artigo=artigo, versoes=WikiRepository.versoes_artigo(article_id),
                           pode_editar_wiki=pode_editar("wiki"), page_title=f"Histórico · {artigo['codigo']}",
                           page_icon="bi-clock-history")


@wiki_bp.route("/versoes/<int:version_id>/restaurar", methods=["POST"])
def restaurar_versao(version_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        nova_id = WikiService.restaurar_versao(version_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
        return redirect(request.referrer or url_for("wiki.gestao"))
    flash("Uma cópia da versão histórica foi criada como rascunho. A versão publicada continua inalterada.", "success")
    return redirect(url_for("wiki.editar_versao", version_id=nova_id))


@wiki_bp.route("/artigos/<int:article_id>/favorito", methods=["POST"])
def favorito(article_id):
    if not WikiRepository.buscar_artigo_publicado(article_id):
        abort(404)
    user_id = session.get("usuario_id")
    acao = request.form.get("acao")
    if acao == "remover" or (not acao and WikiRepository.usuario_favoritou(user_id, article_id)):
        WikiRepository.remover_favorito(user_id, article_id)
        flash("Artigo removido dos favoritos.", "success")
    else:
        WikiRepository.favoritar(user_id, article_id)
        flash("Artigo adicionado aos favoritos.", "success")
    return redirect(url_for("wiki.visualizar_artigo", article_id=article_id))


@wiki_bp.route("/favoritos")
def favoritos():
    return render_template("wiki/favoritos.html", artigos=WikiRepository.favoritos_usuario(session.get("usuario_id")),
                           page_title="Meus favoritos", page_icon="bi-bookmark-star",
                           page_description="Atalhos pessoais para os artigos que você marcou para consultar novamente.")


@wiki_bp.route("/minhas-leituras")
def minhas_leituras():
    return render_template("wiki/minhas_leituras.html", leituras=WikiRepository.leituras_pendentes_usuario(session.get("usuario_id")),
                           page_title="Leituras pendentes", page_icon="bi-journal-check",
                           page_description="Documentos atribuídos a você que precisam ser lidos e ter a ciência confirmada.")


@wiki_bp.route("/acompanhamento-leituras")
def acompanhamento_leituras():
    perfil = (session.get("usuario_perfil") or "").upper()
    acesso_global = perfil in {"ADMIN", "DIRETORIA", "ADMINISTRATIVO_GESTOR"}
    departamentos_geridos = WikiRepository.departamentos_geridos_usuario(session.get("usuario_id"))
    if not acesso_global and not departamentos_geridos:
        abort(403)
    escopo = None if acesso_global else [item["id"] for item in departamentos_geridos]
    return render_template(
        "wiki/acompanhamento_leituras.html",
        leituras=WikiRepository.resumo_leituras_obrigatorias(escopo),
        departamentos_geridos=[] if acesso_global else departamentos_geridos,
        page_title="Acompanhamento de leituras", page_icon="bi-journal-check",
        page_description="Artigos com ciência obrigatória, confirmações, pendências e prazos.",
    )


@wiki_bp.route("/acompanhamento-leituras/<int:version_id>")
def detalhe_acompanhamento_leituras(version_id):
    perfil = (session.get("usuario_perfil") or "").upper()
    acesso_global = perfil in {"ADMIN", "DIRETORIA", "ADMINISTRATIVO_GESTOR"}
    departamentos_geridos = WikiRepository.departamentos_geridos_usuario(session.get("usuario_id"))
    if not acesso_global and not departamentos_geridos:
        abort(403)
    escopo = None if acesso_global else [item["id"] for item in departamentos_geridos]
    pessoas = WikiRepository.detalhe_leituras_obrigatorias(version_id, escopo)
    if not pessoas:
        abort(404)
    return render_template(
        "wiki/acompanhamento_leitura_detalhe.html", pessoas=pessoas, artigo=pessoas[0],
        page_title=f"Ciência · {pessoas[0]['codigo']}", page_icon="bi-people-check",
        page_description="Acompanhe o status individual de leitura desta versão publicada.",
    )


@wiki_bp.route("/versoes/<int:version_id>/ciencia", methods=["POST"])
def confirmar_leitura(version_id):
    try:
        WikiService.confirmar_leitura(version_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "warning")
    else:
        flash("Ciência de leitura registrada.", "success")
    return redirect(request.referrer or url_for("wiki.minhas_leituras"))


@wiki_bp.route("/versoes/<int:version_id>/atribuir-leitura", methods=["POST"])
def atribuir_leitura(version_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.atribuir_leitura(version_id, request.form.get("due_at") or None,
                                     request.form.get("department_id") or None, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Leitura obrigatória atribuída aos usuários elegíveis.", "success")
    return redirect(request.referrer or url_for("wiki.gestao"))


@wiki_bp.route("/artigos/<int:article_id>/sugerir-alteracao", methods=["POST"])
def sugerir_alteracao(article_id):
    try:
        resultado = WikiService.sugerir_alteracao(
            article_id, session.get("usuario_id"), request.form.get("suggestion"),
            session.get("usuario_email"), url_for("wiki.visualizar_artigo", article_id=article_id, _external=True),
        )
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        if resultado.get("email_enviado"):
            flash("Sugestão registrada e gestor do departamento avisado por e-mail.", "success")
        else:
            flash("Sugestão registrada, mas não foi possível enviar o aviso por e-mail ao gestor. Confira o cadastro do departamento e o serviço de e-mail.", "warning")
    return redirect(url_for("wiki.visualizar_artigo", article_id=article_id))


@wiki_bp.route("/trilhas", methods=["GET", "POST"])
def trilhas():
    if request.method == "POST":
        if not pode_editar("wiki"):
            abort(403)
        try:
            WikiService.criar_trilha(request.form, session.get("usuario_id"))
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível salvar a trilha de onboarding.", "danger")
        else:
            flash("Trilha de onboarding criada.", "success")
            return redirect(url_for("wiki.trilhas"))
    return render_template("wiki/trilhas.html", trilhas=WikiRepository.trilhas_usuario(session.get("usuario_id")),
                           departamentos=WikiRepository.departamentos(), artigos=WikiRepository.artigos_publicados_trilha(),
                           pode_editar_wiki=pode_editar("wiki"), page_title="Onboarding e trilhas",
                           page_icon="bi-signpost-split",
                           page_description="Trilhas organizadas em etapas para orientar integrações e atividades de aprendizagem.")


@wiki_bp.route("/trilhas/<int:path_id>")
def visualizar_trilha(path_id):
    trilha = WikiRepository.trilha_usuario(path_id, session.get("usuario_id"))
    if not trilha:
        abort(404)
    passos = WikiRepository.passos_trilha_usuario(path_id, session.get("usuario_id"))
    return render_template("wiki/trilha.html", passos=passos, trilha=trilha,
                           page_title="Etapas da trilha", page_icon="bi-signpost-split")


@wiki_bp.route("/trilhas/etapas/<int:step_id>/concluir", methods=["POST"])
def concluir_etapa_trilha(step_id):
    if not WikiRepository.concluir_etapa_trilha(step_id, session.get("usuario_id")):
        abort(404)
    flash("Etapa marcada como concluída.", "success")
    return redirect(request.referrer or url_for("wiki.trilhas"))


@wiki_bp.route("/responsabilidades", methods=["GET", "POST"])
def responsabilidades():
    if request.method == "POST":
        if not pode_editar("wiki"):
            abort(403)
        try:
            WikiService.criar_atividade_raci(request.form, session.get("usuario_id"))
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível salvar a atividade RACI.", "danger")
        else:
            flash("Atividade RACI enviada para aprovação.", "success")
            return redirect(url_for("wiki.responsabilidades"))
    return render_template("wiki/responsabilidades.html", atividades=WikiRepository.responsabilidades(),
                           departamentos=WikiRepository.departamentos(), pode_editar_wiki=pode_editar("wiki"),
                           page_title="Matriz de responsabilidades RACI", page_icon="bi-diagram-3",
                           page_description="Visualize quem executa (R), responde (A), é consultado (C) ou informado (I) em cada atividade.")


@wiki_bp.route("/responsabilidades/<int:activity_id>")
def visualizar_responsabilidade(activity_id):
    atividade = WikiRepository.detalhe_responsabilidade(activity_id)
    if not atividade:
        abort(404)
    return render_template(
        "wiki/responsabilidade.html", atividade=atividade,
        page_title=atividade["activity"], page_icon="bi-diagram-3",
        page_description="Detalhes das áreas e dos papéis definidos nesta atividade.",
    )


@wiki_bp.route("/responsabilidades/<int:activity_id>/editar", methods=["GET", "POST"])
def editar_responsabilidade(activity_id):
    if not pode_editar("wiki"):
        abort(403)
    atividade = WikiRepository.buscar_responsabilidade(activity_id)
    if not atividade:
        abort(404)
    if request.method == "POST":
        try:
            WikiService.atualizar_atividade_raci(activity_id, request.form, session.get("usuario_id"))
        except ValueError as erro:
            flash(str(erro), "danger")
        except Exception:
            flash("Não foi possível atualizar a atividade RACI.", "danger")
        else:
            flash("Atividade RACI atualizada e enviada para aprovação.", "success")
            return redirect(url_for("wiki.responsabilidades"))
    selecionados = {role: set() for role in ("R", "A", "C", "I")}
    for item in atividade.get("roles", []):
        selecionados.setdefault(item["role"], set()).add(int(item["department_id"]))
    return render_template(
        "wiki/responsabilidades.html", atividades=WikiRepository.responsabilidades(),
        departamentos=WikiRepository.departamentos(), pode_editar_wiki=True,
        atividade_edicao=atividade, raci_selecionados=selecionados,
        page_title=f"Editar atividade RACI · {atividade['activity']}", page_icon="bi-diagram-3",
        page_description="Edite os papéis e reenvie a atividade para aprovação.",
    )


@wiki_bp.route("/responsabilidades/<int:activity_id>/excluir", methods=["POST"])
def excluir_responsabilidade(activity_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.arquivar_atividade_raci(activity_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "warning")
    except Exception:
        flash("Não foi possível remover a atividade RACI.", "danger")
    else:
        flash("Atividade RACI removida da matriz e arquivada para preservar o histórico.", "success")
    return redirect(url_for("wiki.responsabilidades"))


@wiki_bp.route("/responsabilidades/<int:activity_id>/aprovar", methods=["POST"])
def aprovar_responsabilidade(activity_id):
    try:
        WikiService.aprovar_atividade_raci(activity_id, session.get("usuario_id"), session.get("usuario_perfil"))
    except PermissionError as erro:
        abort(403, description=str(erro))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Atividade RACI aprovada e publicada.", "success")
    return redirect(url_for("wiki.responsabilidades"))


@wiki_bp.route("/artigos/<int:article_id>/versoes/nova", methods=["POST"])
def nova_versao(article_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        version_id = WikiService.criar_versao(article_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
        return redirect(url_for("wiki.gestao"))
    flash("Novo rascunho de versão criado.", "success")
    return redirect(url_for("wiki.editar_versao", version_id=version_id))


@wiki_bp.route("/versoes/<int:version_id>/editar", methods=["GET", "POST"])
def editar_versao(version_id):
    if not pode_editar("wiki"):
        abort(403)
    versao = WikiRepository.buscar_versao(version_id)
    if not versao or versao.get("status") != "DRAFT":
        abort(404)
    if request.method == "POST":
        try:
            WikiService.salvar_rascunho(version_id, request.form, session.get("usuario_id"))
        except (ValueError, RuntimeError) as erro:
            flash(str(erro), "danger")
            versao = WikiRepository.buscar_versao(version_id)
        else:
            flash("Rascunho salvo.", "success")
            versao = WikiRepository.buscar_versao(version_id)
    return render_template("wiki/artigo_form.html", artigo={}, versao=versao,
                           anexos=WikiRepository.anexos_versao(version_id),
                           departamentos=WikiRepository.departamentos(), categorias=WikiRepository.categorias(),
                           page_title=f"Editar rascunho · {versao['codigo']}", page_icon="bi-pencil-square")


@wiki_bp.route("/versoes/<int:version_id>/anexos", methods=["POST"])
def upload_anexo(version_id):
    if not pode_editar("wiki"):
        abort(403)
    request.max_content_length = WikiService.MAX_ANEXO_BYTES + 1024 * 1024
    try:
        WikiService.salvar_anexo(version_id, request.files.get("arquivo"), session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
    except Exception:
        flash("Não foi possível armazenar o anexo privado.", "danger")
    else:
        flash("Anexo enviado ao armazenamento privado da Wiki.", "success")
    return redirect(url_for("wiki.editar_versao", version_id=version_id))


@wiki_bp.route("/anexos/<int:attachment_id>")
def baixar_anexo(attachment_id):
    anexo = WikiRepository.anexo_publicado(attachment_id)
    if not anexo:
        abort(404)
    path = Path(current_app.config["STORAGE_PATH"]) / "private" / "wiki" / anexo["storage_key"]
    try:
        path.resolve().relative_to((Path(current_app.config["STORAGE_PATH"]) / "private" / "wiki").resolve())
    except ValueError:
        abort(404)
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype=anexo["mime_type"], as_attachment=True, download_name=anexo["nome_original"], max_age=0)


@wiki_bp.route("/anexos/<int:attachment_id>/visualizar")
def visualizar_anexo_imagem(attachment_id):
    anexo = WikiRepository.anexo_publicado(attachment_id)
    if not anexo or not (anexo.get("mime_type") or "").startswith("image/"):
        abort(404)
    pasta = Path(current_app.config["STORAGE_PATH"]) / "private" / "wiki"
    path = pasta / anexo["storage_key"]
    try:
        path.resolve().relative_to(pasta.resolve())
    except ValueError:
        abort(404)
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype=anexo["mime_type"], as_attachment=False, max_age=0)


@wiki_bp.route("/versoes/<int:version_id>/revisao", methods=["POST"])
def enviar_revisao(version_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.enviar_revisao(version_id, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Versão enviada para revisão.", "success")
    return redirect(url_for("wiki.gestao"))


@wiki_bp.route("/versoes/<int:version_id>/aprovar", methods=["POST"])
def aprovar_versao(version_id):
    try:
        WikiService.aprovar(version_id, session.get("usuario_id"), session.get("usuario_perfil"))
    except PermissionError as erro:
        abort(403, description=str(erro))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Versão aprovada. A publicação pode ser concluída.", "success")
    return redirect(url_for("wiki.gestao"))


@wiki_bp.route("/versoes/<int:version_id>/ajustes", methods=["POST"])
def solicitar_ajustes(version_id):
    try:
        WikiService.solicitar_ajustes(version_id, session.get("usuario_id"), session.get("usuario_perfil"), request.form.get("motivo"))
    except PermissionError as erro:
        abort(403, description=str(erro))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Ajustes solicitados ao autor.", "success")
    return redirect(url_for("wiki.gestao"))


@wiki_bp.route("/versoes/<int:version_id>/publicar", methods=["POST"])
def publicar_versao(version_id):
    try:
        artigo_id = WikiService.publicar(version_id, session.get("usuario_id"), session.get("usuario_perfil"))
    except PermissionError as erro:
        abort(403, description=str(erro))
    except ValueError as erro:
        flash(str(erro), "danger")
        return redirect(url_for("wiki.gestao"))
    flash("Versão publicada.", "success")
    return redirect(url_for("wiki.visualizar_artigo", article_id=artigo_id))


@wiki_bp.route("/artigos/<int:article_id>/arquivar", methods=["POST"])
def arquivar_artigo(article_id):
    try:
        WikiService.arquivar(article_id, session.get("usuario_id"), session.get("usuario_perfil"))
    except PermissionError as erro:
        abort(403, description=str(erro))
    flash("Artigo arquivado; o histórico foi preservado.", "success")
    return redirect(url_for("wiki.gestao"))


@wiki_bp.route("/sugestoes/<int:suggestion_id>/triagem", methods=["POST"])
def triar_sugestao(suggestion_id):
    if not pode_editar("wiki"):
        abort(403)
    try:
        WikiService.tratar_sugestao(suggestion_id, request.form, session.get("usuario_id"))
    except ValueError as erro:
        flash(str(erro), "danger")
    else:
        flash("Triagem da sugestão atualizada.", "success")
    return redirect(url_for("wiki.gestao"))
