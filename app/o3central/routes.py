import hashlib

from flask import Blueprint, abort, current_app, flash, jsonify, make_response, redirect, render_template, request, send_file, session, url_for

from app.core.auditoria import registrar_evento
from app.core.access_control import (
    pode_editar_o3central_configuracoes,
    pode_editar_o3central_gateways,
    pode_editar_o3central_instaladores,
    pode_editar_o3central_terminais,
    pode_excluir_o3central,
)
from app.o3central.service import O3CentralService
from app.o3central.artifact_service import O3CentralArtifactError, O3CentralArtifactService
from app.o3central.windows_artifact_service import (
    O3CentralWindowsArtifactError, O3CentralWindowsArtifactService,
)
from app.o3central.pfsense_artifact_service import (
    O3CentralPfsenseArtifactError, O3CentralPfsenseArtifactService,
)
from app.o3central.pfsense_install_service import (
    O3CentralPfsenseInstallError, construir_comando_instalacao,
)
from app.o3central.windows_build_service import (
    O3CentralWindowsBuildError, O3CentralWindowsBuildService,
)
from app.o3central.settings_service import O3CentralSettingsError, O3CentralSettingsService
from pathlib import Path


o3central_bp = Blueprint("o3central", __name__, url_prefix="/operacoes/o3central")


@o3central_bp.before_request
def carregar_configuracao_o3central():
    O3CentralSettingsService.apply(current_app.config)


@o3central_bp.route("/configuracoes", methods=["GET", "POST"])
def configuracoes():
    if request.method == "POST":
        if not pode_editar_o3central_configuracoes():
            abort(403)
        values = request.form.to_dict()
        generate = str(request.form.get("generate") or "").strip()
        if generate:
            try:
                values[generate] = O3CentralSettingsService.gerar_valor(generate)
            except O3CentralSettingsError as erro:
                flash(str(erro), "danger")
                return redirect(url_for("o3central.configuracoes"))
        try:
            O3CentralSettingsService.save(current_app.config, values)
        except O3CentralSettingsError as erro:
            flash(str(erro), "danger")
        else:
            registrar_evento("O3CENTRAL_CONFIGURACAO_ATUALIZADA", "o3central_configuracoes", None, {
                "windows_builder_enabled": current_app.config.get("O3CENTRAL_WINDOWS_BUILDER_ENABLED", False),
                "windows_agent_version": current_app.config.get("O3CENTRAL_WINDOWS_AGENT_VERSION", ""),
            })
            flash("Configurações do O3Cloud Central salvas. O worker precisa receber o token correspondente e ser reiniciado se ele foi alterado.", "success")
        return redirect(url_for("o3central.configuracoes"))

    valores = O3CentralSettingsService.current_values(current_app.config)
    resposta = make_response(render_template(
        "o3central/settings.html", values=valores,
        configured_secrets=O3CentralSettingsService.configured_secrets(current_app.config),
        pode_editar_o3central_configuracoes=pode_editar_o3central_configuracoes(),
    ))
    resposta.headers["Cache-Control"] = "private, no-store"
    resposta.headers["Pragma"] = "no-cache"
    return resposta


@o3central_bp.route("/configuracoes/revelar", methods=["POST"])
def revelar_configuracao():
    if not pode_editar_o3central_configuracoes():
        abort(403)
    key = str(request.form.get("key") or "")
    if key not in O3CentralSettingsService.SECRET_KEYS:
        abort(400)
    valor = str(current_app.config.get(key) or "")
    if not valor:
        return jsonify({"error": "Campo ainda não configurado."}), 404
    registrar_evento("O3CENTRAL_SEGREDO_VISUALIZADO", "o3central_configuracoes", None, {"campo": key})
    resposta = jsonify({"value": valor})
    resposta.headers["Cache-Control"] = "private, no-store"
    resposta.headers["Pragma"] = "no-cache"
    return resposta


@o3central_bp.route("/")
def index():
    filtros = {
        "cliente_id": request.args.get("cliente_id", type=int),
        "status": request.args.get("status") or None,
    }
    return render_template("o3central/index.html", **O3CentralService.contexto_index(filtros))


@o3central_bp.route("/gateways/novo", methods=["GET", "POST"])
def novo_gateway():
    cliente_id = request.values.get("cliente_id", type=int)
    contexto = O3CentralService.contexto_form(cliente_id)
    contexto["gateway"] = request.form if request.method == "POST" else {"cliente_id": cliente_id}
    if request.method == "POST":
        try:
            gateway_id = O3CentralService.criar_gateway(request.form, session.get("usuario_email") or "sistema")
        except ValueError as erro:
            flash(str(erro), "danger")
            return render_template("o3central/gateway_form.html", **contexto)
        gateway_criado = O3CentralService.repository.buscar_gateway(gateway_id)
        registrar_evento("O3CENTRAL_GATEWAY_CRIADO", "o3central_gateways", gateway_id, {
            "cliente_id": gateway_criado.get("cliente_id"),
            "ambiente_id": gateway_criado.get("ambiente_id"),
            "nome": request.form.get("nome"),
        })
        flash("Gateway cadastrado como pendente. Nenhuma identidade foi emitida nesta fase.", "success")
        return redirect(url_for("o3central.detalhe_gateway", gateway_id=gateway_id))
    return render_template("o3central/gateway_form.html", **contexto)


@o3central_bp.route("/gateways/<int:gateway_id>")
def detalhe_gateway(gateway_id):
    gateway = O3CentralService.repository.buscar_gateway(gateway_id)
    if not gateway:
        flash("Gateway não encontrado.", "warning")
        return redirect(url_for("o3central.index"))
    return render_template(
        "o3central/gateway_detail.html", gateway=gateway,
        servicos=O3CentralService.repository.listar_servicos(gateway_id),
    )


@o3central_bp.route("/gateways/<int:gateway_id>/editar", methods=["GET", "POST"])
@o3central_bp.route("/gateways/<int:gateway_id>/conexao", methods=["GET", "POST"])
def editar_gateway(gateway_id):
    if not pode_editar_o3central_gateways():
        abort(403)
    gateway = O3CentralService.repository.buscar_gateway(gateway_id)
    if not gateway:
        flash("Gateway não encontrado.", "warning")
        return redirect(url_for("o3central.index"))
    if gateway.get("status") == "REVOGADO":
        flash("Não é possível editar um gateway revogado.", "warning")
        return redirect(url_for("o3central.detalhe_gateway", gateway_id=gateway_id))
    ambientes = O3CentralService.repository.listar_ambientes_cliente(gateway["cliente_id"])
    if request.method == "POST":
        anterior = {
            "nome": gateway.get("nome"),
            "ambiente_id": gateway.get("ambiente_id"),
            "endpoint_publico": gateway.get("endpoint_publico"),
            "endereco_escuta": gateway.get("endereco_escuta"),
            "portal_url": gateway.get("portal_url"),
            "redes": [rede["cidr"] for rede in gateway.get("redes", [])],
        }
        try:
            O3CentralService.atualizar_gateway(
                gateway_id, request.form, session.get("usuario_email") or "sistema"
            )
        except ValueError as erro:
            flash(str(erro), "danger")
            gateway.update(request.form)
            gateway["redes"] = request.form.get("redes", "")
            return render_template("o3central/gateway_connection_form.html", gateway=gateway, ambientes=ambientes)
        registrar_evento("O3CENTRAL_GATEWAY_ATUALIZADO", "o3central_gateways", gateway_id, {
            "anterior": anterior,
            "novo": {
                "nome": request.form.get("nome"),
                "ambiente_id": request.form.get("ambiente_id") or None,
                "endpoint_publico": request.form.get("endpoint_publico"),
                "endereco_escuta": request.form.get("endereco_escuta"),
                "portal_url": request.form.get("portal_url"),
                "redes": request.form.get("redes"),
            },
        })
        flash("Gateway atualizado. As redes e serviços serão sincronizados na próxima comunicação; mudanças no endereço de escuta também exigem atualizar a configuração e reiniciar o serviço no pfSense.", "success")
        return redirect(url_for("o3central.detalhe_gateway", gateway_id=gateway_id))
    return render_template("o3central/gateway_connection_form.html", gateway=gateway, ambientes=ambientes)


@o3central_bp.route("/gateways/<int:gateway_id>/revogar", methods=["POST"])
def revogar_gateway(gateway_id):
    if not pode_editar_o3central_gateways():
        abort(403)
    usuario_email = session.get("usuario_email") or "sistema"
    gateway = O3CentralService.repository.revogar_gateway(gateway_id, usuario_email)
    if not gateway:
        flash("Gateway não encontrado ou já revogado.", "warning")
        return redirect(url_for("o3central.index"))
    registrar_evento("O3CENTRAL_GATEWAY_REVOGADO", "o3central_gateways", gateway_id, {
        "uuid": gateway["uuid"], "nome": gateway["nome"],
        "tickets_revogados": gateway["tickets_revogados"],
        "terminais_revogados": gateway["terminais_revogados"],
    })
    flash("Gateway revogado; tickets ativos e terminais associados também foram revogados.", "success")
    return redirect(url_for("o3central.detalhe_gateway", gateway_id=gateway_id))


@o3central_bp.route("/gateways/<int:gateway_id>/servicos/novo", methods=["GET", "POST"])
def novo_servico(gateway_id):
    gateway = O3CentralService.repository.buscar_gateway(gateway_id)
    if not gateway:
        flash("Gateway não encontrado.", "warning")
        return redirect(url_for("o3central.index"))
    dados = request.form if request.method == "POST" else request.args
    contexto = O3CentralService.contexto_servico_form(gateway, dados)
    if request.method == "POST":
        try:
            servico_id = O3CentralService.criar_servico(
                gateway_id, request.form, session.get("usuario_email") or "sistema"
            )
        except ValueError as erro:
            flash(str(erro), "danger")
            return render_template("o3central/service_form.html", **contexto)
        registrar_evento("O3CENTRAL_SERVICO_CRIADO", "o3central_servicos", servico_id, {
            "gateway_id": gateway_id, "origem": request.form.get("origem"),
            "nome": request.form.get("nome"),
        })
        flash("Serviço publicado cadastrado com sucesso.", "success")
        return redirect(url_for("o3central.detalhe_servico", servico_id=servico_id))
    return render_template("o3central/service_form.html", **contexto)


@o3central_bp.route("/servicos/<int:servico_id>")
def detalhe_servico(servico_id):
    servico = O3CentralService.repository.buscar_servico(servico_id)
    if not servico:
        flash("Serviço não encontrado.", "warning")
        return redirect(url_for("o3central.index"))
    return render_template("o3central/service_detail.html", servico=servico)


@o3central_bp.route("/servicos/<int:servico_id>/editar", methods=["GET", "POST"])
def editar_servico(servico_id):
    servico = O3CentralService.repository.buscar_servico(servico_id)
    if not servico:
        flash("Serviço publicado não encontrado.", "warning")
        return redirect(url_for("o3central.index"))
    gateway = O3CentralService.repository.buscar_gateway(servico["gateway_id"])
    if not gateway or gateway.get("status") == "REVOGADO":
        flash("O gateway deste serviço está indisponível para edição.", "warning")
        return redirect(url_for("o3central.detalhe_servico", servico_id=servico_id))

    dados = request.form if request.method == "POST" else dict(servico)
    if request.method == "GET" and request.args.get("ambiente_id"):
        dados["ambiente_id"] = request.args.get("ambiente_id")
    contexto = O3CentralService.contexto_servico_form(gateway, dados)
    contexto.update(servico_id=servico_id, modo_edicao=True)
    if request.method == "POST":
        anterior = {
            chave: servico.get(chave) for chave in (
                "ambiente_id", "proxmox_inventory_id", "origem", "nome",
                "ip_destino", "porta_destino", "porta_local", "tipo",
            )
        }
        try:
            O3CentralService.atualizar_servico(
                servico_id, request.form, session.get("usuario_email") or "sistema"
            )
        except ValueError as erro:
            flash(str(erro), "danger")
            return render_template("o3central/service_form.html", **contexto)
        registrar_evento("O3CENTRAL_SERVICO_ATUALIZADO", "o3central_servicos", servico_id, {
            "gateway_id": gateway["id"], "anterior": anterior,
            "novo": {chave: request.form.get(chave) for chave in (
                "ambiente_id", "proxmox_inventory_id", "origem", "nome",
                "ip_destino", "porta_destino", "porta_local", "tipo",
            )},
        })
        flash("Serviço publicado atualizado. O gateway aplicará a alteração na próxima sincronização.", "success")
        return redirect(url_for("o3central.detalhe_servico", servico_id=servico_id))
    return render_template("o3central/service_form.html", **contexto)


@o3central_bp.route("/terminais")
def terminais():
    filtros = {
        "cliente_id": request.args.get("cliente_id", type=int),
        "status": request.args.get("status") or None,
    }
    return render_template("o3central/terminals.html", **O3CentralService.contexto_terminais(filtros))


@o3central_bp.route("/terminais/<int:terminal_id>")
def detalhe_terminal(terminal_id):
    contexto = O3CentralService.contexto_terminal(terminal_id)
    if not contexto:
        flash("Terminal não encontrado.", "warning")
        return redirect(url_for("o3central.terminais"))
    return render_template("o3central/terminal_detail.html", **contexto)


@o3central_bp.route("/terminais/<int:terminal_id>/revogar", methods=["POST"])
def revogar_terminal(terminal_id):
    if not pode_editar_o3central_terminais():
        abort(403)
    terminal = O3CentralService.repository.revogar_terminal(
        terminal_id, session.get("usuario_email") or "sistema"
    )
    if not terminal:
        flash("Terminal não encontrado ou já revogado.", "warning")
        return redirect(url_for("o3central.detalhe_terminal", terminal_id=terminal_id))
    registrar_evento("O3CENTRAL_TERMINAL_REVOGADO", "o3central_terminais", terminal_id, {
        "uuid": terminal["uuid"], "hostname": terminal["hostname"],
        "local_ip": terminal.get("local_ip"),
    })
    flash("Terminal revogado. A credencial foi invalidada e os serviços autorizados removidos.", "success")
    return redirect(url_for("o3central.detalhe_terminal", terminal_id=terminal_id))


@o3central_bp.route("/terminais/<int:terminal_id>/excluir", methods=["POST"])
def excluir_terminal_revogado(terminal_id):
    if not pode_excluir_o3central():
        abort(403)
    terminal = O3CentralService.repository.excluir_terminal_revogado(terminal_id)
    if not terminal:
        flash("Somente terminais revogados podem ser excluídos.", "warning")
        return redirect(url_for("o3central.terminais"))
    registrar_evento("O3CENTRAL_TERMINAL_EXCLUIDO", "o3central_terminais", terminal_id, {
        "uuid": terminal["uuid"], "hostname": terminal["hostname"],
        "local_ip": terminal.get("local_ip"),
    })
    flash("Terminal revogado excluído permanentemente.", "success")
    return redirect(url_for("o3central.terminais"))


@o3central_bp.route("/terminais/<int:terminal_id>/concessoes", methods=["POST"])
def atualizar_concessoes_terminal(terminal_id):
    if not pode_editar_o3central_terminais():
        flash("Você não tem permissão para alterar as concessões deste terminal.", "danger")
        return redirect(url_for("o3central.detalhe_terminal", terminal_id=terminal_id))
    try:
        total = O3CentralService.atualizar_concessoes_terminal(
            terminal_id, request.form.getlist("servicos_ids"),
            session.get("usuario_email") or "sistema",
        )
    except ValueError as erro:
        flash(str(erro), "danger")
        return redirect(url_for("o3central.detalhe_terminal", terminal_id=terminal_id))
    registrar_evento("O3CENTRAL_TERMINAL_PERMISSOES_ATUALIZADAS", "o3central_terminais", terminal_id, {
        "servicos_total": total,
    })
    flash("Concessões do terminal atualizadas.", "success")
    return redirect(url_for("o3central.detalhe_terminal", terminal_id=terminal_id))


@o3central_bp.route("/tickets")
def tickets():
    filtros = {
        "gateway_id": request.args.get("gateway_id", type=int),
        "status": request.args.get("status") or None,
    }
    return render_template("o3central/tickets.html", **O3CentralService.contexto_tickets(filtros))


@o3central_bp.route("/tickets/novo", methods=["GET", "POST"])
def novo_ticket():
    if not pode_editar_o3central_instaladores():
        flash("A geração de tickets exige permissão de edição em Implantação ou O3Central - Instaladores.", "danger")
        return redirect(url_for("o3central.tickets"))
    dados = request.form if request.method == "POST" else request.args
    contexto = O3CentralService.contexto_ticket_form(dados)
    gateway_id_fixo = request.args.get("gateway_id", type=int)
    tipo_fixo = request.args.get("tipo")
    gateway_fixo = (
        O3CentralService.repository.buscar_gateway(gateway_id_fixo)
        if gateway_id_fixo and tipo_fixo in O3CentralService.TIPOS_TICKET else None
    )
    contexto["gateway_fixo"] = gateway_fixo
    contexto["tipo_fixo"] = tipo_fixo
    pasta_artefatos = current_app.config["O3CENTRAL_ARTIFACT_PATH"]
    candidatos_linux = [
        item for item in O3CentralArtifactService.listar(pasta_artefatos)
        if item.get("platform") == "linux" and item.get("status") == "CANDIDATO"
    ]
    pacote_linux_incluido = O3CentralArtifactService.pacote_distribuicao()
    pacote_windows_incluido = O3CentralWindowsArtifactService.pacote_distribuicao()
    candidatos_windows = O3CentralWindowsArtifactService.listar_candidatos_registrados(pasta_artefatos)
    contexto["plataformas_disponiveis"] = (
        (["LINUX"] if candidatos_linux or pacote_linux_incluido else [])
        + (["WINDOWS"] if candidatos_windows or pacote_windows_incluido else [])
    )
    if request.method == "POST":
        try:
            tipo_solicitado = str(request.form.get("tipo") or "").strip().upper()
            plataformas_solicitadas = request.form.getlist("plataformas")
            if tipo_solicitado == "AGENT_LINK":
                versao_incluida_linux = (
                    tuple(int(parte) for parte in pacote_linux_incluido["version"].split("."))
                    if pacote_linux_incluido else None
                )
                versoes_linux_candidatas = [
                    tuple(int(parte) for parte in item["version"].split("."))
                    for item in candidatos_linux
                    if item.get("version") and all(parte.isdigit() for parte in item["version"].split("."))
                ]
                pacote_linux_mais_novo = bool(
                    versao_incluida_linux
                    and (not versoes_linux_candidatas or max(versoes_linux_candidatas) < versao_incluida_linux)
                )
                if "LINUX" in plataformas_solicitadas and pacote_linux_mais_novo:
                    manifesto, criado = O3CentralArtifactService.registrar_pacote_distribuicao(
                        pasta_artefatos, session.get("usuario_email") or "sistema",
                    )
                    if criado:
                        registrar_evento("O3CENTRAL_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                            "platform": manifesto["platform"], "version": manifesto["version"],
                            "architecture": manifesto["architecture"], "size_bytes": manifesto["size_bytes"],
                            "sha256": manifesto["sha256"], "status": manifesto["status"],
                        })
                if "WINDOWS" in plataformas_solicitadas and pacote_windows_incluido:
                    manifesto, criado = O3CentralWindowsArtifactService.registrar_pacote_distribuicao(
                        pasta_artefatos, session.get("usuario_email") or "sistema",
                    )
                    if criado:
                        registrar_evento("O3CENTRAL_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                            "platform": manifesto["platform"], "version": manifesto["version"],
                            "architecture": manifesto["architecture"], "size_bytes": manifesto["size_bytes"],
                            "sha256": manifesto["sha256"], "status": manifesto["status"],
                        })
                if "LINUX" in plataformas_solicitadas:
                    if not (current_app.config.get("PUBLIC_BASE_URL") or "").startswith("https://"):
                        raise O3CentralArtifactError("PUBLIC_BASE_URL precisa estar configurada em HTTPS para gerar instaladores Linux personalizados.")
                    if not candidatos_linux and not pacote_linux_incluido:
                        raise O3CentralArtifactError("Nenhum pacote Linux candidato está disponível para gerar o instalador.")
                windows_builder = bool(current_app.config.get("O3CENTRAL_WINDOWS_BUILDER_ENABLED"))
                if tipo_solicitado == "AGENT_LINK" and "WINDOWS" in plataformas_solicitadas and windows_builder:
                    if not current_app.config.get("PUBLIC_BASE_URL"):
                        raise O3CentralWindowsBuildError("PUBLIC_BASE_URL precisa estar configurada em HTTPS.")
                    if (not current_app.config.get("O3CENTRAL_BUILD_ENCRYPTION_KEY")
                            or not current_app.config.get("O3CENTRAL_BUILD_WORKER_TOKEN")):
                        raise O3CentralWindowsBuildError("Configure as chaves do worker antes de gerar instaladores personalizados.")
                    candidatos_windows = O3CentralWindowsArtifactService.listar_candidatos_registrados(pasta_artefatos)
                    versao_windows = str(current_app.config.get("O3CENTRAL_WINDOWS_AGENT_VERSION") or "").strip()
                    if not versao_windows:
                        versao_windows = candidatos_windows[0]["version"] if candidatos_windows else ""
                    if not versao_windows:
                        raise O3CentralWindowsBuildError(
                            "Configure a versão em Configurações > O3Cloud Central para gerar instaladores Windows."
                        )
                    O3CentralWindowsBuildService.validar_preparacao(
                        current_app.config.get("PUBLIC_BASE_URL"), versao_windows,
                        current_app.config,
                    )
            criados = O3CentralService.criar_tickets(
                request.form, session.get("usuario_email") or "sistema"
            )
        except ValueError as erro:
            flash(str(erro), "danger")
            return render_template("o3central/ticket_form.html", **contexto)
        cards = []
        for criado in criados:
            ticket = O3CentralService.repository.buscar_ticket(criado["id"])
            registrar_evento("O3CENTRAL_TICKET_CRIADO", "o3central_tickets", criado["id"], {
                "gateway_id": ticket["gateway_id"], "tipo": ticket["tipo"],
                "plataforma": ticket["plataforma"], "max_instalacoes": ticket["max_instalacoes"],
            })
            card = {"ticket": ticket}
            personalizado_windows = (
                ticket["tipo"] == "AGENT_LINK" and ticket.get("plataforma") == "WINDOWS"
                and current_app.config.get("O3CENTRAL_WINDOWS_BUILDER_ENABLED")
            )
            personalizado_linux = ticket["tipo"] == "AGENT_LINK" and ticket.get("plataforma") == "LINUX"
            if not personalizado_windows and not personalizado_linux:
                card["token"] = criado["token"]
            if personalizado_linux:
                candidatos = [
                    item for item in O3CentralArtifactService.listar(pasta_artefatos)
                    if item.get("platform") == "linux" and item.get("status") == "CANDIDATO"
                ]
                try:
                    if not candidatos:
                        raise O3CentralArtifactError("Nenhum pacote Linux candidato está disponível.")
                    pacote_linux = max(
                        candidatos,
                        key=lambda item: tuple(int(parte) for parte in item.get("version", "0").split(".") if parte.isdigit()),
                    )
                    pacote_path = Path(pasta_artefatos) / Path(pacote_linux["stored_name"]).name
                    card["instalador_linux"] = O3CentralArtifactService.criar_instalador_personalizado(
                        pacote_path, Path(pasta_artefatos) / "linux-custom", ticket["uuid"],
                        current_app.config["PUBLIC_BASE_URL"], criado["token"],
                    )
                except (O3CentralArtifactError, OSError) as erro:
                    card["build_error_linux"] = str(erro)
                    try:
                        O3CentralService.revogar_ticket(ticket["id"])
                    except Exception:
                        current_app.logger.exception("Could not revoke ticket after Linux installer preparation failed")
            if ticket["tipo"] == "AGENT_LINK" and ticket.get("plataforma") == "WINDOWS":
                candidatos = O3CentralWindowsArtifactService.listar_candidatos_registrados(pasta_artefatos)
                card["instalador_windows"] = candidatos[0] if candidatos else None
                if personalizado_windows:
                    versao_windows = str(current_app.config.get("O3CENTRAL_WINDOWS_AGENT_VERSION") or "").strip()
                    if not versao_windows:
                        versao_windows = candidatos[0]["version"] if candidatos else ""
                    try:
                        card["build_job"] = O3CentralWindowsBuildService.enfileirar(
                            ticket, criado["token"], current_app.config.get("PUBLIC_BASE_URL"),
                            versao_windows, session.get("usuario_email") or "sistema",
                            current_app.config,
                        )
                    except O3CentralWindowsBuildError as erro:
                        card["build_error"] = str(erro)
                        try:
                            O3CentralService.revogar_ticket(ticket["id"])
                        except Exception:
                            current_app.logger.exception("Could not revoke ticket after Windows build preparation failed")
                    except Exception:
                        current_app.logger.exception("Could not enqueue personalized Windows build")
                        card["build_error"] = "Não foi possível preparar o build. O ticket será revogado; tente gerar uma nova instalação após corrigir o worker."
            if ticket["tipo"] in ("GATEWAY", "GATEWAY_UPDATE", "GATEWAY_REINSTALL"):
                try:
                    artifacts = O3CentralPfsenseArtifactService.listar(pasta_artefatos)
                    if artifacts:
                        gateway = O3CentralService.repository.buscar_gateway(ticket["gateway_id"])
                        ca_path = current_app.config.get("O3CENTRAL_MANAGER_CA_PATH")
                        ca_certificate = None
                        if ca_path:
                            ca_path = Path(ca_path)
                            if ca_path.is_symlink() or not ca_path.is_file():
                                raise O3CentralPfsenseInstallError("Arquivo da CA TLS do Manager indisponível.")
                            ca_certificate = ca_path.read_text(encoding="ascii")
                        base_url = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
                        package_url = f"{base_url}/api/o3central/v1/install/pfsense/{artifacts[0]['sha256']}/package"
                        card["instalacao_pfsense"] = construir_comando_instalacao(
                            base_url, package_url, artifacts[0]["sha256"], gateway,
                            criado["token"], ca_certificate,
                        )
                except (O3CentralPfsenseInstallError, OSError, UnicodeError) as erro:
                    card["erro_instalacao"] = str(erro)
            cards.append(card)
        resposta = make_response(render_template(
            "o3central/ticket_created.html", cards=cards,
        ))
        resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        resposta.headers["Pragma"] = "no-cache"
        return resposta
    return render_template("o3central/ticket_form.html", **contexto)


@o3central_bp.route("/tickets/<int:ticket_id>")
def detalhe_ticket(ticket_id):
    ticket = O3CentralService.repository.buscar_ticket(ticket_id)
    if not ticket:
        flash("Ticket não encontrado.", "warning")
        return redirect(url_for("o3central.tickets"))
    build_job = (O3CentralWindowsBuildService.status_ticket(ticket_id, current_app.config)
                 if ticket.get("tipo") == "AGENT_LINK" and ticket.get("plataforma") == "WINDOWS" else None)
    linux_installer = None
    if ticket.get("tipo") == "AGENT_LINK" and ticket.get("plataforma") == "LINUX":
        candidate = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"]) / "linux-custom" / f"o3central-agent-linux-{ticket['uuid']}.tar.gz"
        if candidate.is_file() and not candidate.is_symlink():
            linux_installer = {"name": candidate.name, "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()}
    return render_template("o3central/ticket_detail.html", ticket=ticket, build_job=build_job,
                           linux_installer=linux_installer)


@o3central_bp.route("/tickets/<int:ticket_id>/build-status")
def status_build_windows(ticket_id):
    if not pode_editar_o3central_instaladores():
        abort(403)
    job = O3CentralWindowsBuildService.status_ticket(ticket_id, current_app.config)
    if not job:
        abort(404)
    resposta = jsonify({"status": job["status"], "sha256": job.get("arquivo_sha256"),
                        "download_url": url_for("o3central.baixar_instalador_windows_ticket", ticket_id=ticket_id)
                        if job["status"] == "PRONTO" else None})
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@o3central_bp.route("/tickets/<int:ticket_id>/instalador-windows")
def baixar_instalador_windows_ticket(ticket_id):
    if not pode_editar_o3central_instaladores():
        abort(403)
    job = O3CentralWindowsBuildService.status_ticket(ticket_id, current_app.config)
    path = O3CentralWindowsBuildService.download_path(job, current_app.config)
    if not path:
        abort(404)
    response = send_file(path, as_attachment=True, download_name=job["arquivo_nome"],
                         mimetype="application/vnd.microsoft.portable-executable", conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = job["arquivo_sha256"]
    return response


@o3central_bp.route("/tickets/<int:ticket_id>/instalador-linux")
def baixar_instalador_linux_ticket(ticket_id):
    if not pode_editar_o3central_instaladores():
        abort(403)
    ticket = O3CentralService.repository.buscar_ticket(ticket_id)
    if (not ticket or ticket.get("tipo") != "AGENT_LINK" or ticket.get("plataforma") != "LINUX"
            or ticket.get("status") != "ATIVO"):
        abort(404)
    arquivo = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"]) / "linux-custom" / f"o3central-agent-linux-{ticket['uuid']}.tar.gz"
    if not arquivo.is_file() or arquivo.is_symlink():
        abort(404)
    digest = hashlib.sha256(arquivo.read_bytes()).hexdigest()
    response = send_file(arquivo, as_attachment=True, download_name=arquivo.name,
                         mimetype="application/gzip", conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = digest
    return response


@o3central_bp.route("/tickets/<int:ticket_id>/revogar", methods=["POST"])
def revogar_ticket(ticket_id):
    if not pode_editar_o3central_instaladores():
        flash("A revogação de tickets exige perfil ADMIN ou OPERAÇÕES.", "danger")
        return redirect(url_for("o3central.detalhe_ticket", ticket_id=ticket_id))
    try:
        O3CentralService.revogar_ticket(ticket_id)
    except ValueError as erro:
        flash(str(erro), "danger")
        return redirect(url_for("o3central.detalhe_ticket", ticket_id=ticket_id))
    registrar_evento("O3CENTRAL_TICKET_REVOGADO", "o3central_tickets", ticket_id, {})
    flash("Ticket revogado. O token não poderá mais ser utilizado.", "success")
    return redirect(url_for("o3central.detalhe_ticket", ticket_id=ticket_id))


@o3central_bp.route("/tickets/<int:ticket_id>/excluir", methods=["POST"])
def excluir_ticket(ticket_id):
    if not pode_excluir_o3central():
        abort(403)
    ticket = O3CentralService.repository.excluir_ticket_removivel(ticket_id)
    if not ticket:
        flash("Somente tickets AGENT_LINK, consumidos, revogados ou expirados podem ser excluídos.", "warning")
        return redirect(url_for("o3central.tickets"))
    registrar_evento("O3CENTRAL_TICKET_EXCLUIDO", "o3central_tickets", ticket_id, {
        "gateway_id": ticket["gateway_id"], "tipo": ticket["tipo"],
        "plataforma": ticket["plataforma"], "uuid": ticket["uuid"],
    })
    flash("Ticket excluído.", "success")
    return redirect(url_for("o3central.tickets", gateway_id=ticket["gateway_id"]))


@o3central_bp.route("/gateways/<int:gateway_id>/excluir", methods=["POST"])
def excluir_gateway_revogado(gateway_id):
    if not pode_excluir_o3central():
        abort(403)
    gateway = O3CentralService.repository.excluir_gateway_revogado(gateway_id)
    if not gateway:
        flash("Somente gateways revogados podem ser excluídos.", "warning")
        return redirect(url_for("o3central.index"))
    registrar_evento("O3CENTRAL_GATEWAY_REVOGADO_EXCLUIDO", "o3central_gateways", gateway_id, {
        "cliente_id": gateway["cliente_id"], "nome": gateway["nome"],
        "uuid": gateway["uuid"], "tickets": gateway["tickets"],
        "terminais": gateway["terminais"], "servicos": gateway["servicos"],
    })
    flash("Gateway revogado e seus dados associados foram excluídos.", "success")
    return redirect(url_for("o3central.index"))


@o3central_bp.route("/artefatos/linux", methods=["GET", "POST"])
def artefatos_linux():
    diretorio = current_app.config["O3CENTRAL_ARTIFACT_PATH"]
    if request.method == "POST":
        if session.get("usuario_perfil") not in ("ADMIN", "OPERACOES"):
            abort(403)
        if request.form.get("action") == "register_distribution":
            try:
                manifesto, criado = O3CentralArtifactService.registrar_pacote_distribuicao(
                    diretorio, session.get("usuario_email") or "sistema",
                )
            except O3CentralArtifactError as erro:
                flash(str(erro), "danger")
            else:
                if criado:
                    registrar_evento("O3CENTRAL_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                        "platform": manifesto["platform"], "version": manifesto["version"],
                        "architecture": manifesto["architecture"], "size_bytes": manifesto["size_bytes"],
                        "sha256": manifesto["sha256"], "status": manifesto["status"],
                    })
                    flash("Pacote Linux incluído registrado como candidato.", "success")
                else:
                    flash("Este pacote Linux já estava registrado.", "info")
                return redirect(url_for("o3central.artefatos_linux"))
        else:
            arquivo = request.files.get("artifact")
            if not arquivo or not arquivo.filename:
                flash("Selecione um pacote Linux tar.gz.", "danger")
            elif request.content_length and request.content_length > O3CentralArtifactService.MAX_ARCHIVE_BYTES + 1024 * 1024:
                flash("O pacote excede o limite de 100 MiB.", "danger")
            else:
                try:
                    manifesto = O3CentralArtifactService.registrar_upload(
                        arquivo, diretorio, session.get("usuario_email") or "sistema"
                    )
                except O3CentralArtifactError as erro:
                    flash(str(erro), "danger")
                else:
                    registrar_evento("O3CENTRAL_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                        "platform": manifesto["platform"], "version": manifesto["version"],
                        "architecture": manifesto["architecture"], "size_bytes": manifesto["size_bytes"],
                        "sha256": manifesto["sha256"], "status": manifesto["status"],
                    })
                    flash("Artefato Linux validado e registrado como CANDIDATO.", "success")
                    return redirect(url_for("o3central.artefatos_linux"))
    return render_template(
        "o3central/artifacts_linux.html",
        artifacts=[item for item in O3CentralArtifactService.listar(diretorio)
                   if item.get("platform") == "linux"],
        pacote_distribuicao=O3CentralArtifactService.pacote_distribuicao(),
    )


@o3central_bp.route("/artefatos/linux/<string:sha256>/download")
def baixar_artefato_linux(sha256):
    if not pode_editar_o3central_instaladores():
        abort(403)
    if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
        abort(404)
    diretorio = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"])
    manifesto = next((item for item in O3CentralArtifactService.listar(diretorio)
                     if item.get("platform") == "linux" and item.get("sha256") == sha256), None)
    if not manifesto:
        abort(404)
    arquivo = diretorio / Path(manifesto["stored_name"]).name
    if not arquivo.is_file() or arquivo.is_symlink():
        abort(404)
    registrar_evento("O3CENTRAL_ARTEFATO_BAIXADO", "o3central_artifacts", None, {
        "platform": manifesto["platform"], "version": manifesto["version"],
        "sha256": sha256,
    })
    response = send_file(arquivo, as_attachment=True, download_name=arquivo.name,
                         mimetype="application/gzip", conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = sha256
    return response


@o3central_bp.route("/artefatos/windows/<string:sha256>/download")
def baixar_artefato_windows(sha256):
    if not pode_editar_o3central_instaladores():
        abort(403)
    if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
        abort(404)
    diretorio = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"])
    manifesto = next((item for item in O3CentralArtifactService.listar(diretorio)
                      if item.get("name") == "o3central-agent-windows-setup"
                      and item.get("sha256") == sha256), None)
    if not manifesto:
        abort(404)
    arquivo = diretorio / Path(manifesto["stored_name"]).name
    if not arquivo.is_file() or arquivo.is_symlink():
        abort(404)
    registrar_evento("O3CENTRAL_ARTEFATO_BAIXADO", "o3central_artifacts", None, {
        "platform": "windows", "version": manifesto["version"], "sha256": sha256,
    })
    response = send_file(arquivo, as_attachment=True, download_name=arquivo.name,
                         mimetype="application/vnd.microsoft.portable-executable", conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = sha256
    return response


@o3central_bp.route("/artefatos/pfsense", methods=["GET", "POST"])
def artefatos_pfsense():
    diretorio = current_app.config["O3CENTRAL_ARTIFACT_PATH"]
    if request.method == "POST":
        if not pode_editar_o3central_instaladores():
            abort(403)
        if request.form.get("action") == "register_distribution":
            try:
                artifact, criado = O3CentralPfsenseArtifactService.registrar_pacote_distribuicao(
                    diretorio, session.get("usuario_email") or "sistema",
                )
            except O3CentralPfsenseArtifactError as erro:
                flash(str(erro), "danger")
            else:
                if criado:
                    registrar_evento("O3CENTRAL_PFSENSE_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                        "version": artifact["version"], "sha256": artifact["sha256"],
                        "size_bytes": artifact["size_bytes"], "status": artifact["status"],
                    })
                    flash("Pacote incluído registrado como candidato. Confira o SHA-256 antes de gerar tickets.", "success")
                else:
                    flash("Esta versão do pacote já está registrada.", "info")
                return redirect(url_for("o3central.artefatos_pfsense"))
        arquivo = request.files.get("artifact")
        if request.form.get("action") != "register_distribution" and (not arquivo or not arquivo.filename):
            flash("Selecione um pacote nativo pfSense .pkg.", "danger")
        elif request.form.get("action") != "register_distribution" and request.content_length and request.content_length > O3CentralPfsenseArtifactService.MAX_BYTES + 1024 * 1024:
            flash("O pacote excede o limite de 350 MiB.", "danger")
        elif request.form.get("action") != "register_distribution":
            try:
                artifact = O3CentralPfsenseArtifactService.registrar_upload(
                    arquivo, request.form.get("version"), diretorio,
                    session.get("usuario_email") or "sistema",
                )
            except O3CentralPfsenseArtifactError as erro:
                flash(str(erro), "danger")
            else:
                registrar_evento("O3CENTRAL_PFSENSE_ARTEFATO_CRIADO", "o3central_artifacts", None, {
                    "version": artifact["version"], "sha256": artifact["sha256"],
                    "size_bytes": artifact["size_bytes"], "status": artifact["status"],
                })
                flash("Pacote pfSense registrado como CANDIDATO. Confira a versão e o SHA-256 antes de gerar tickets.", "success")
                return redirect(url_for("o3central.artefatos_pfsense"))
    artifacts = O3CentralPfsenseArtifactService.listar(diretorio)
    pacote_distribuicao = O3CentralPfsenseArtifactService.pacote_distribuicao()
    return render_template(
        "o3central/artifacts_pfsense.html",
        artifacts=artifacts,
        pacote_distribuicao=pacote_distribuicao,
        pacote_distribuicao_registrado=bool(
            pacote_distribuicao and any(
                item.get("sha256") == pacote_distribuicao["sha256"] for item in artifacts
            )
        ),
    )


@o3central_bp.route("/artefatos/pfsense/download-distribuicao")
def baixar_pacote_pfsense_distribuicao():
    if not pode_editar_o3central_instaladores():
        abort(403)
    pacote = O3CentralPfsenseArtifactService.pacote_distribuicao()
    if not pacote:
        abort(404)
    registrar_evento("O3CENTRAL_PFSENSE_PACOTE_DISTRIBUICAO_BAIXADO", "o3central_artifacts", None, {
        "version": pacote["version"], "sha256": pacote["sha256"],
    })
    response = send_file(
        pacote["path"], as_attachment=True, download_name=pacote["name"],
        mimetype="application/octet-stream", conditional=True,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = pacote["sha256"]
    return response


@o3central_bp.route("/artefatos/pfsense/<string:sha256>/download")
def baixar_pacote_pfsense_candidato(sha256):
    if not pode_editar_o3central_instaladores():
        abort(403)
    if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
        abort(404)
    manifesto = O3CentralPfsenseArtifactService.buscar_sha(
        sha256, current_app.config["O3CENTRAL_ARTIFACT_PATH"]
    )
    if not manifesto:
        abort(404)
    diretorio = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"])
    nome = Path(manifesto["stored_name"]).name
    arquivo = diretorio / nome
    if nome != manifesto["stored_name"] or arquivo.is_symlink() or not arquivo.is_file():
        abort(404)
    registrar_evento("O3CENTRAL_PFSENSE_ARTEFATO_BAIXADO", "o3central_artifacts", None, {
        "version": manifesto["version"], "sha256": sha256,
    })
    response = send_file(
        arquivo, as_attachment=True, download_name=arquivo.name,
        mimetype="application/octet-stream", conditional=True,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Artifact-SHA256"] = sha256
    return response
