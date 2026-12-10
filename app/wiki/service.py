import re
import hashlib
import html
import json
import logging
import secrets
import unicodedata
import os
import uuid
import zipfile
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from app.wiki.content import extrair_texto, sanitizar_html
from app.wiki.repository import WikiRepository
from app.core.email import EmailService


logger = logging.getLogger(__name__)


class WikiService:
    TIPOS_ARTIGO = {"PROCESSO", "POP", "POLITICA", "MANUAL", "FAQ", "COMUNICADO", "MODELO", "INSTITUCIONAL", "ONBOARDING"}
    PERFIS_APROVADORES = {"ADMIN", "DIRETORIA", "ADMINISTRATIVO_GESTOR"}
    MAX_ANEXO_BYTES = 50 * 1024 * 1024
    MAX_TOTAL_ANEXOS_BYTES = 5 * 1024 * 1024 * 1024
    EXTENSOES_ANEXO = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
    @staticmethod
    def slugify(value):
        texto = unicodedata.normalize("NFKD", value or "")
        texto = texto.encode("ascii", "ignore").decode("ascii").lower()
        return re.sub(r"[^a-z0-9]+", "-", texto).strip("-")

    @classmethod
    def criar_departamento(cls, form, actor, actor_id=None):
        nome = (form.get("nome") or "").strip()
        if not nome or len(nome) > 120:
            raise ValueError("Informe um nome de departamento com até 120 caracteres.")
        if WikiRepository.departamento_nome_existe(nome):
            raise ValueError("Já existe um departamento com esse nome.")
        descricao = (form.get("descricao") or "").strip()
        if not descricao:
            raise ValueError("A descrição do departamento é obrigatória.")
        slug = cls.slugify(form.get("slug") or nome)
        if not slug:
            raise ValueError("O identificador do departamento é inválido.")
        def inteiro(chave):
            valor = (form.get(chave) or "").strip()
            if not valor:
                return None
            if not valor.isdigit():
                raise ValueError("Selecione um gestor e informe uma ordem válida.")
            return int(valor)
        membros = []
        for value in form.getlist("membros") if hasattr(form, "getlist") else []:
            if str(value).isdigit():
                membros.append(int(value))
        gestor_id, substituto_id = inteiro("gestor_user_id"), inteiro("substituto_user_id")
        if not gestor_id:
            raise ValueError("Selecione o gestor do departamento.")
        if not membros:
            raise ValueError("Selecione pelo menos um integrante do departamento.")
        membros = sorted(set(membros + [item for item in (gestor_id, substituto_id) if item]))
        department_id = WikiRepository.criar_departamento({
            "nome": nome, "slug": slug, "descricao": descricao,
            "objetivo": (form.get("objetivo") or "").strip() or None,
            "gestor_user_id": gestor_id, "substituto_user_id": substituto_id,
            "canais": (form.get("canais") or "").strip() or None,
            "ferramentas": (form.get("ferramentas") or "").strip() or None,
            "indicadores": (form.get("indicadores") or "").strip() or None,
            "ordem": inteiro("ordem") or 0, "actor": actor, "membros": membros,
        })
        WikiRepository.registrar_auditoria_wiki(actor_id, "DEPARTAMENTO_CRIADO", "DEPARTAMENTO", department_id)
        return department_id

    @classmethod
    def atualizar_departamento(cls, department_id, form, actor, actor_id=None):
        atual = WikiRepository.buscar_departamento(department_id)
        if not atual:
            raise ValueError("Departamento não encontrado.")
        nome = (form.get("nome") or "").strip()
        if not nome or len(nome) > 120:
            raise ValueError("Informe um nome de departamento com até 120 caracteres.")
        if WikiRepository.departamento_nome_existe(nome, ignorar_id=department_id):
            raise ValueError("Já existe outro departamento com esse nome.")
        descricao = (form.get("descricao") or "").strip()
        if not descricao:
            raise ValueError("A descrição do departamento é obrigatória.")
        slug = cls.slugify(form.get("slug") or nome)
        if not slug:
            raise ValueError("O identificador do departamento é inválido.")
        def inteiro(chave):
            valor = (form.get(chave) or "").strip()
            if not valor:
                return None
            if not valor.isdigit():
                raise ValueError("Seleção de usuário ou ordem inválida.")
            return int(valor)
        membros = sorted({int(value) for value in form.getlist("membros") if str(value).isdigit()}) if hasattr(form, "getlist") else []
        gestor_id, substituto_id = inteiro("gestor_user_id"), inteiro("substituto_user_id")
        if not gestor_id:
            raise ValueError("Selecione o gestor do departamento.")
        if not membros:
            raise ValueError("Selecione pelo menos um integrante do departamento.")
        membros = sorted(set(membros + [item for item in (gestor_id, substituto_id) if item]))
        dados = {
            "nome": nome, "slug": slug,
            "descricao": descricao,
            "objetivo": (form.get("objetivo") or "").strip() or None,
            "gestor_user_id": gestor_id,
            "substituto_user_id": substituto_id,
            "canais": (form.get("canais") or "").strip() or None,
            "ferramentas": (form.get("ferramentas") or "").strip() or None,
            "indicadores": (form.get("indicadores") or "").strip() or None,
            "ordem": inteiro("ordem") or 0, "ativo": 1 if form.get("ativo") == "1" else 0,
            "membros": membros, "actor": actor,
        }
        WikiRepository.atualizar_departamento(department_id, dados)
        WikiRepository.registrar_auditoria_wiki(actor_id, "DEPARTAMENTO_ATUALIZADO", "DEPARTAMENTO", department_id)

    @classmethod
    def excluir_departamento(cls, department_id, actor_id):
        if not WikiRepository.buscar_departamento(department_id):
            raise ValueError("Departamento não encontrado.")
        if WikiRepository.departamento_tem_vinculos(department_id):
            raise ValueError("Este departamento possui artigos, atividades RACI ou trilhas vinculadas. Inative-o pela edição para preservar o histórico.")
        if not WikiRepository.excluir_departamento(department_id):
            raise ValueError("O departamento já foi removido.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "DEPARTAMENTO_EXCLUIDO", "DEPARTAMENTO", department_id)

    @classmethod
    def tratar_sugestao(cls, suggestion_id, form, actor_id):
        status = (form.get("status") or "").upper()
        if status not in {"IN_PROGRESS", "ACCEPTED", "REJECTED", "CLOSED"}:
            raise ValueError("Situação de sugestão inválida.")
        resolution = (form.get("resolution") or "").strip()
        if status in {"ACCEPTED", "REJECTED", "CLOSED"} and not resolution:
            raise ValueError("Informe a resolução antes de concluir a sugestão.")
        if len(resolution) > 2000:
            raise ValueError("A resolução deve ter até 2.000 caracteres.")
        assigned_to = (form.get("assigned_to") or "").strip()
        if assigned_to and not assigned_to.isdigit():
            raise ValueError("Responsável inválido.")
        if not WikiRepository.atualizar_sugestao(suggestion_id, status, int(assigned_to) if assigned_to else actor_id, resolution or None):
            raise ValueError("A sugestão não está mais aberta para triagem.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "SUGESTAO_ATUALIZADA", "SUGESTAO", suggestion_id)

    @classmethod
    def criar_categoria(cls, form, actor):
        nome = (form.get("nome") or "").strip()
        if not nome or len(nome) > 120:
            raise ValueError("Informe o nome da categoria.")
        return WikiRepository.criar_categoria(nome, cls.slugify(form.get("slug") or nome),
                                              (form.get("descricao") or "").strip() or None, actor)

    @classmethod
    def atualizar_categoria(cls, category_id, form, actor_id):
        atual = WikiRepository.buscar_categoria(category_id)
        if not atual or not atual.get("ativo"):
            raise ValueError("Categoria não encontrada ou inativa.")
        nome = (form.get("nome") or "").strip()
        if not nome or len(nome) > 120:
            raise ValueError("Informe o nome da categoria com até 120 caracteres.")
        slug = cls.slugify(form.get("slug") or nome)
        if not slug:
            raise ValueError("O identificador da categoria é inválido.")
        WikiRepository.atualizar_categoria(category_id, nome, slug, (form.get("descricao") or "").strip() or None)
        WikiRepository.registrar_auditoria_wiki(actor_id, "CATEGORIA_ATUALIZADA", "CATEGORIA", category_id)

    @classmethod
    def excluir_categoria(cls, category_id, actor_id):
        if not WikiRepository.buscar_categoria(category_id):
            raise ValueError("Categoria não encontrada.")
        if WikiRepository.categoria_tem_vinculos(category_id):
            raise ValueError("Esta categoria possui artigos ou subcategorias vinculados. Remova os vínculos antes de excluir.")
        if not WikiRepository.excluir_categoria(category_id):
            raise ValueError("A categoria já foi removida.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "CATEGORIA_EXCLUIDA", "CATEGORIA", category_id)

    @classmethod
    def _conteudo(cls, form):
        titulo = (form.get("titulo") or "").strip()
        if not titulo or len(titulo) > 240:
            raise ValueError("Informe um título com até 240 caracteres.")
        resumo = (form.get("resumo") or "").strip()[:1000] or None
        html = sanitizar_html(form.get("conteudo_html") or "")
        texto = extrair_texto(html)
        if not texto:
            raise ValueError("O conteúdo do artigo não pode ficar vazio.")
        data_revisao = (form.get("data_revisao") or "").strip() or None
        processo = {}
        campos_processo = (
            "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
            "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
            "processo_escalonamento", "processo_referencias",
        )
        for campo in campos_processo:
            valor = (form.get(campo) or "").strip()
            limite = 50000 if campo == "processo_etapas" else 12000
            if len(valor) > limite:
                raise ValueError(f"O campo {campo.replace('processo_', '').replace('_', ' ')} excede o limite de {limite} caracteres.")
            processo[campo] = valor or None
        hash_payload = {"html": html, **processo}
        return {"titulo": titulo, "resumo": resumo, "conteudo_html": html, "conteudo_texto": texto,
                **processo, "hash_conteudo": hashlib.sha256(json.dumps(hash_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
                "data_revisao": data_revisao}

    @classmethod
    def criar_artigo(cls, form, actor_id, actor_email):
        dados = cls._conteudo(form)
        tipo = (form.get("tipo") or "PROCESSO").upper()
        if tipo not in cls.TIPOS_ARTIGO:
            raise ValueError("Tipo de artigo inválido.")
        def inteiro(chave):
            valor = (form.get(chave) or "").strip()
            return int(valor) if valor.isdigit() else None
        slug_base = cls.slugify(form.get("slug") or dados["titulo"])
        suffix = secrets.token_hex(3)
        dept = cls.slugify(form.get("department_code") or "INT").upper()[:12]
        prefix = {"POLITICA": "POL", "INSTITUCIONAL": "INS"}.get(tipo, tipo[:3])
        article_id, version_id = WikiRepository.criar_artigo({
            **dados, "codigo": f"{prefix}-{dept}-{suffix.upper()}", "slug": f"{slug_base}-{suffix}",
            "department_id": inteiro("department_id"), "category_id": inteiro("category_id"), "tipo": tipo,
            "classificacao": "INTERNO", "owner_user_id": actor_id, "autor_user_id": actor_id, "actor": actor_email,
        })
        WikiRepository.registrar_auditoria_wiki(actor_id, "ARTIGO_CRIADO", "ARTIGO", article_id, version_id)
        return article_id, version_id

    @classmethod
    def salvar_rascunho(cls, version_id, form, actor_id):
        atual = WikiRepository.buscar_versao(version_id)
        if not atual or atual.get("status") != "DRAFT":
            raise ValueError("Somente versões em rascunho podem ser editadas.")
        dados = cls._conteudo(form)
        hash_atual = atual.get("hash_conteudo")
        WikiRepository.salvar_versao(version_id, dados, hash_atual)
        WikiRepository.registrar_auditoria_wiki(actor_id, "RASCUNHO_EDITADO", "ARTIGO", None, version_id)

    @classmethod
    def criar_versao(cls, artigo_id, actor_id):
        artigo = WikiRepository.buscar_artigo_publicado(artigo_id)
        if not artigo:
            raise ValueError("Artigo publicado não encontrado.")
        dados = cls._conteudo({
            "titulo": artigo["titulo"], "resumo": artigo.get("resumo"), "conteudo_html": artigo["conteudo_html"],
            "data_revisao": artigo.get("data_revisao"),
            **{campo: artigo.get(campo) for campo in (
                "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
                "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
                "processo_escalonamento", "processo_referencias")},
        })
        version_id = WikiRepository.nova_versao(artigo_id, {**dados, "autor_user_id": actor_id})
        WikiRepository.registrar_auditoria_wiki(actor_id, "NOVA_VERSAO_CRIADA", "ARTIGO", artigo_id, version_id)
        return version_id

    @classmethod
    def restaurar_versao(cls, version_id, actor_id):
        antiga = WikiRepository.artigo_por_versao(version_id)
        if not antiga or antiga.get("archived_at"):
            raise ValueError("A versão histórica não está disponível para restauração.")
        article_id, nova_version_id = WikiRepository.restaurar_versao_como_rascunho(version_id, actor_id)
        WikiRepository.registrar_auditoria_wiki(actor_id, "VERSAO_RESTAURADA_COMO_RASCUNHO", "ARTIGO", article_id, nova_version_id, {"source_version_id": version_id})
        return nova_version_id

    @classmethod
    def enviar_revisao(cls, version_id, actor_id):
        versao = WikiRepository.buscar_versao(version_id)
        if not versao or versao.get("status") not in {"DRAFT", "CHANGES_REQUESTED"}:
            raise ValueError("A versão não está disponível para revisão.")
        if versao.get("tipo") in {"PROCESSO", "POP"}:
            obrigatorios = {
                "processo_objetivo": "objetivo", "processo_escopo": "escopo",
                "processo_pre_requisitos": "pré-requisitos", "processo_etapas": "etapas",
                "processo_responsaveis": "responsáveis", "processo_saidas": "saídas",
            }
            faltantes = [rotulo for campo, rotulo in obrigatorios.items() if not (versao.get(campo) or "").strip()]
            if faltantes:
                raise ValueError("Complete os campos obrigatórios do processo antes de enviar para revisão: " + ", ".join(faltantes) + ".")
        if not WikiRepository.transicionar_versao(version_id, ("DRAFT", "CHANGES_REQUESTED"), "IN_REVIEW", actor_id):
            raise ValueError("A versão não está disponível para revisão.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "REVISAO_SOLICITADA", "VERSAO", None, version_id)

    @classmethod
    def aprovar(cls, version_id, actor_id, actor_profile):
        if (actor_profile or "").upper() not in cls.PERFIS_APROVADORES:
            raise PermissionError("A aprovação de documentos é restrita a Administradores, Diretoria e Administrativo Gestor.")
        atual = WikiRepository.buscar_versao(version_id)
        if not atual or atual.get("status") != "IN_REVIEW":
            raise ValueError("Somente versões em revisão podem ser aprovadas.")
        # Perfis aprovadores podem aprovar suas próprias versões conforme a regra de governança definida.
        if not WikiRepository.transicionar_versao(version_id, ("IN_REVIEW",), "APPROVED", actor_id):
            raise ValueError("A versão mudou durante a aprovação. Atualize a tela e tente novamente.")
        WikiRepository.registrar_aprovacao(version_id, actor_id, "APPROVED")
        WikiRepository.registrar_auditoria_wiki(actor_id, "VERSAO_APROVADA", "ARTIGO", None, version_id)

    @classmethod
    def solicitar_ajustes(cls, version_id, actor_id, actor_profile, motivo):
        if (actor_profile or "").upper() not in cls.PERFIS_APROVADORES:
            raise PermissionError("A solicitação de ajustes é restrita aos perfis aprovadores da Wiki.")
        motivo = (motivo or "").strip()
        if not motivo:
            raise ValueError("Informe o que deve ser ajustado no documento.")
        if not WikiRepository.transicionar_versao(version_id, ("IN_REVIEW",), "CHANGES_REQUESTED", actor_id, motivo[:2000]):
            raise ValueError("A versão não está aguardando revisão.")
        WikiRepository.registrar_aprovacao(version_id, actor_id, "CHANGES_REQUESTED", motivo[:2000])
        WikiRepository.registrar_auditoria_wiki(actor_id, "AJUSTES_SOLICITADOS", "VERSAO", None, version_id)

    @classmethod
    def publicar(cls, version_id, actor_id, actor_profile):
        atual = WikiRepository.buscar_versao(version_id)
        perfil = (actor_profile or "").upper()
        if perfil not in cls.PERFIS_APROVADORES:
            raise PermissionError("A publicação é restrita a Administradores, Diretoria e Administrativo Gestor.")
        if perfil in cls.PERFIS_APROVADORES and atual and atual.get("status") == "IN_REVIEW":
            cls.aprovar(version_id, actor_id, perfil)
        artigo_id = WikiRepository.publicar_versao(version_id)
        WikiRepository.registrar_auditoria_wiki(actor_id, "VERSAO_PUBLICADA", "ARTIGO", artigo_id, version_id)
        return artigo_id

    @classmethod
    def arquivar(cls, article_id, actor_id, actor_profile):
        if (actor_profile or "").upper() not in {"ADMIN", "DIRETORIA"}:
            raise PermissionError("Somente Administradores e Diretoria podem arquivar documentos.")
        WikiRepository.arquivar_artigo(article_id)
        WikiRepository.registrar_auditoria_wiki(actor_id, "ARTIGO_ARQUIVADO", "ARTIGO", article_id)

    @classmethod
    def criar_atividade_raci(cls, form, actor_id):
        activity = (form.get("activity") or "").strip()
        if not activity or len(activity) > 240:
            raise ValueError("Informe uma atividade com até 240 caracteres.")
        roles = {}
        for role in ("r", "a", "c", "i"):
            values = form.getlist(f"{role}_dept_ids") if hasattr(form, "getlist") else []
            roles[role.upper()] = sorted({int(value) for value in values if str(value).isdigit()})
        if len(roles["A"]) != 1:
            raise ValueError("Uma atividade RACI publicada deve ter exatamente um setor A (responsável final).")
        if not roles["R"]:
            raise ValueError("Uma atividade RACI publicada precisa ter ao menos um setor R (executor).")
        return WikiRepository.criar_atividade_raci({
            "activity": activity, "descricao": (form.get("descricao") or "").strip() or None,
            "article_id": int(form.get("article_id")) if (form.get("article_id") or "").isdigit() else None,
            "created_by": actor_id, "roles": roles,
        })

    @classmethod
    def atualizar_atividade_raci(cls, activity_id, form, actor_id):
        atual = WikiRepository.buscar_responsabilidade(activity_id)
        if not atual:
            raise ValueError("Atividade RACI não encontrada ou arquivada.")
        activity = (form.get("activity") or "").strip()
        if not activity or len(activity) > 240:
            raise ValueError("Informe uma atividade com até 240 caracteres.")
        roles = {}
        for role in ("r", "a", "c", "i"):
            values = form.getlist(f"{role}_dept_ids") if hasattr(form, "getlist") else []
            roles[role.upper()] = sorted({int(value) for value in values if str(value).isdigit()})
        if len(roles["A"]) != 1:
            raise ValueError("Uma atividade RACI deve ter exatamente um setor A (responsável final).")
        if not roles["R"]:
            raise ValueError("Uma atividade RACI precisa ter ao menos um setor R (executor).")
        article_value = (form.get("article_id") or "").strip()
        if article_value and not article_value.isdigit():
            raise ValueError("O artigo relacionado é inválido.")
        WikiRepository.atualizar_atividade_raci(activity_id, {
            "activity": activity,
            "descricao": (form.get("descricao") or "").strip() or None,
            "article_id": int(article_value) if article_value else None,
            "roles": roles,
        })
        WikiRepository.registrar_auditoria_wiki(actor_id, "RACI_ATUALIZADA", "RACI", activity_id)

    @classmethod
    def aprovar_atividade_raci(cls, activity_id, actor_id, actor_profile):
        if (actor_profile or "").upper() not in cls.PERFIS_APROVADORES:
            raise PermissionError("A aprovação da matriz RACI é restrita a Administradores, Diretoria e Administrativo Gestor.")
        if not WikiRepository.publicar_raci(activity_id, actor_id):
            raise ValueError("A atividade não está aguardando aprovação.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "RACI_PUBLICADA", "RACI", activity_id)

    @classmethod
    def arquivar_atividade_raci(cls, activity_id, actor_id):
        if not WikiRepository.arquivar_raci(activity_id):
            raise ValueError("Atividade RACI não encontrada ou já arquivada.")
        WikiRepository.registrar_auditoria_wiki(actor_id, "RACI_ARQUIVADA", "RACI", activity_id)

    @classmethod
    def atribuir_leitura(cls, version_id, due_at, department_id, actor_id):
        versao = WikiRepository.versao_publicada(version_id)
        if not versao or versao.get("published_version_id") != version_id or versao.get("archived_at"):
            raise ValueError("A leitura obrigatória só pode ser atribuída a uma versão publicada vigente.")
        if due_at:
            from datetime import date
            try:
                if date.fromisoformat(due_at) < date.today():
                    raise ValueError("O prazo de ciência não pode estar no passado.")
            except ValueError as erro:
                if "não pode" in str(erro):
                    raise
                raise ValueError("Informe uma data limite válida.")
        if department_id is not None and not str(department_id).isdigit():
            raise ValueError("Departamento inválido.")
        WikiRepository.atribuir_leituras(version_id, due_at, int(department_id) if department_id else None)
        WikiRepository.registrar_auditoria_wiki(actor_id, "CIENCIA_ATRIBUIDA", "ARTIGO", versao["article_id"], version_id)

    @classmethod
    def confirmar_leitura(cls, version_id, user_id):
        pendente = WikiRepository.leitura_usuario(version_id, user_id)
        if not pendente or pendente.get("status") != "PENDING":
            raise ValueError("Não existe uma ciência pendente para esta versão.")
        if not WikiRepository.confirmar_leitura(version_id, user_id):
            raise ValueError("A ciência já foi registrada ou revogada.")
        WikiRepository.registrar_auditoria_wiki(user_id, "CIENCIA_CONFIRMADA", "VERSAO", None, version_id)

    @classmethod
    def sugerir_alteracao(cls, article_id, user_id, suggestion, actor_email=None, article_url=None):
        texto = (suggestion or "").strip()
        if not texto or len(texto) > 4000:
            raise ValueError("A sugestão deve ter de 1 a 4.000 caracteres.")
        artigo = WikiRepository.buscar_artigo_publicado(article_id)
        if not artigo:
            raise ValueError("Artigo publicado não encontrado.")
        suggestion_id = WikiRepository.criar_sugestao(article_id, user_id, texto)
        WikiRepository.registrar_auditoria_wiki(user_id, "SUGESTAO_CRIADA", "ARTIGO", article_id)
        gestor_email = (artigo.get("gestor_email") or "").strip()
        if not gestor_email:
            return {"id": suggestion_id, "email_enviado": False, "motivo": "gestor_sem_email"}

        codigo = artigo.get("codigo") or f"#{article_id}"
        titulo = artigo.get("titulo") or "Artigo da Wiki"
        departamento = artigo.get("departamento") or "Sem departamento"
        assunto = f"Sugestão de alteração na O3Cloud Wiki · {codigo}"
        corpo = (
            f"Olá {artigo.get('gestor_nome') or 'gestor(a)'},\n\n"
            f"{actor_email or 'Um colaborador'} sugeriu uma alteração no artigo {codigo} — {titulo}.\n"
            f"Departamento: {departamento}\n\n"
            f"Sugestão:\n{texto}\n\n"
            f"Acesse a Wiki para revisar: {article_url or '/wiki/'}\n"
        )
        corpo_html = (
            f"<p>Olá {html.escape(artigo.get('gestor_nome') or 'gestor(a)')},</p>"
            f"<p><strong>{html.escape(actor_email or 'Um colaborador')}</strong> sugeriu uma alteração no artigo "
            f"<strong>{html.escape(codigo)} — {html.escape(titulo)}</strong>.</p>"
            f"<p>Departamento: {html.escape(departamento)}</p>"
            f"<p><strong>Sugestão:</strong></p><p>{html.escape(texto).replace(chr(10), '<br>')}</p>"
            f"<p><a href=\"{html.escape(article_url or '/wiki/', quote=True)}\">Abrir artigo na Wiki</a></p>"
        )
        try:
            resultado_email = EmailService.enviar(assunto, corpo, [gestor_email], corpo_html=corpo_html)
            if resultado_email.get("enviado"):
                return {"id": suggestion_id, "email_enviado": True, "destinatario": gestor_email}
            logger.warning("Aviso de sugestão da Wiki não enviado", extra={"operation": "WIKI_SUGGESTION_EMAIL_FAILED", "recipient": gestor_email, "failure_reason": resultado_email.get("motivo")})
            return {"id": suggestion_id, "email_enviado": False, "motivo": resultado_email.get("motivo") or "email_nao_enviado"}
        except Exception as erro:
            logger.exception("Falha ao avisar gestor sobre sugestão da Wiki", extra={"operation": "WIKI_SUGGESTION_EMAIL_FAILED", "recipient": gestor_email, "exception_type": type(erro).__name__})
            return {"id": suggestion_id, "email_enviado": False, "motivo": "falha_smtp"}

    @classmethod
    def criar_trilha(cls, form, actor_id):
        nome = (form.get("nome") or "").strip()
        if not nome or len(nome) > 180:
            raise ValueError("Informe um nome de trilha com até 180 caracteres.")
        version_ids = []
        values = form.getlist("version_ids") if hasattr(form, "getlist") else []
        for value in values:
            if str(value).isdigit():
                version_ids.append(int(value))
        version_ids = list(dict.fromkeys(version_ids))
        if not version_ids:
            raise ValueError("Selecione pelo menos um artigo publicado para a trilha.")
        versoes_validas = {int(item["version_id"]) for item in WikiRepository.artigos_publicados_trilha()}
        if any(version_id not in versoes_validas for version_id in version_ids):
            raise ValueError("A trilha só pode incluir versões publicadas e vigentes.")
        if hasattr(form, "get"):
            def ordem(version_id):
                try:
                    return max(1, int(form.get(f"ordem_{version_id}") or 9999))
                except (TypeError, ValueError):
                    return 9999
            version_ids.sort(key=lambda version_id: (ordem(version_id), version_id))
        department_id = (form.get("department_id") or "").strip()
        if department_id and not department_id.isdigit():
            raise ValueError("Departamento inválido.")
        return WikiRepository.criar_trilha({
            "nome": nome, "descricao": (form.get("descricao") or "").strip() or None,
            "department_id": int(department_id) if department_id else None,
            "funcao": (form.get("funcao") or "").strip() or None,
            "version_ids": version_ids, "created_by": actor_id,
        })

    @classmethod
    def salvar_anexo(cls, version_id, arquivo, actor_id):
        versao = WikiRepository.buscar_versao(version_id)
        if not versao or versao.get("status") != "DRAFT":
            raise ValueError("Anexos só podem ser enviados para rascunhos.")
        if not arquivo or not arquivo.filename:
            raise ValueError("Selecione um arquivo para enviar.")
        original = secure_filename(Path(arquivo.filename).name)
        extensao = Path(original).suffix.lower()
        if not original or extensao not in cls.EXTENSOES_ANEXO:
            raise ValueError("Formato de arquivo não permitido para a Wiki.")
        arquivo.stream.seek(0, os.SEEK_END)
        tamanho = arquivo.stream.tell()
        arquivo.stream.seek(0)
        if tamanho <= 0 or tamanho > cls.MAX_ANEXO_BYTES:
            raise ValueError("Cada arquivo deve ter no máximo 50 MB e não pode estar vazio.")
        if WikiRepository.tamanho_anexos() + tamanho > cls.MAX_TOTAL_ANEXOS_BYTES:
            raise ValueError("O armazenamento da Wiki atingiu o limite de 5 GB.")
        mime = cls._validar_mime(arquivo.stream, extensao)
        storage_key = f"{uuid.uuid4().hex}{extensao}"
        pasta = Path(current_app.config["STORAGE_PATH"]) / "private" / "wiki"
        pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(pasta, 0o700)
        except OSError:
            pass
        destino = pasta / storage_key
        arquivo.save(destino)
        try:
            os.chmod(destino, 0o600)
            digest = hashlib.sha256()
            with destino.open("rb") as stream:
                for bloco in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(bloco)
            attachment_id = WikiRepository.inserir_anexo({
                "version_id": version_id, "storage_key": storage_key, "nome_original": original,
                "mime_type": mime, "tamanho": tamanho, "sha256": digest.hexdigest(), "created_by": actor_id,
            })
        except Exception:
            destino.unlink(missing_ok=True)
            raise
        WikiRepository.registrar_auditoria_wiki(actor_id, "ANEXO_CRIADO", "ANEXO", attachment_id, version_id)
        return attachment_id

    @classmethod
    def _validar_mime(cls, stream, extensao):
        stream.seek(0)
        cabecalho = stream.read(16)
        stream.seek(0)
        if extensao == ".pdf" and cabecalho.startswith(b"%PDF-"):
            return "application/pdf"
        if extensao == ".png" and cabecalho.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if extensao in (".jpg", ".jpeg") and cabecalho.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if extensao == ".gif" and cabecalho[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        if extensao == ".webp" and cabecalho[:4] == b"RIFF" and cabecalho[8:12] == b"WEBP":
            return "image/webp"
        if extensao in (".doc", ".xls") and cabecalho.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            return "application/msword" if extensao == ".doc" else "application/vnd.ms-excel"
        if extensao in (".docx", ".xlsx"):
            try:
                with zipfile.ZipFile(stream) as pacote:
                    nomes = set(pacote.namelist())
                    total = sum(item.file_size for item in pacote.infolist())
                    if len(nomes) > 10000 or total > 500 * 1024 * 1024:
                        raise ValueError("O arquivo Office excede os limites internos de segurança.")
                    exigido = "word/document.xml" if extensao == ".docx" else "xl/workbook.xml"
                    if "[Content_Types].xml" in nomes and exigido in nomes:
                        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if extensao == ".docx" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            except zipfile.BadZipFile:
                pass
        if extensao in (".txt", ".csv"):
            stream.seek(0)
            conteudo = stream.read()
            stream.seek(0)
            if b"\x00" not in conteudo:
                try:
                    conteudo.decode("utf-8-sig")
                    return "text/plain" if extensao == ".txt" else "text/csv"
                except UnicodeDecodeError:
                    pass
        stream.seek(0)
        raise ValueError("O tipo real do arquivo não corresponde à extensão permitida.")
