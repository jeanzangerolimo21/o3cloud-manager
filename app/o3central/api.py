import hmac
import json
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, jsonify, request, send_file

from app.core.logging_config import get_request_id
from app.core.version import obter_versao_aplicacao
from app.o3central.api_service import O3CentralApiService, O3CentralApiValidationError
from app.o3central.pfsense_artifact_service import O3CentralPfsenseArtifactService
from app.o3central.windows_build_service import (
    O3CentralWindowsBuildError, O3CentralWindowsBuildService,
)
from app.repositories.o3central_windows_build_repository import O3CentralWindowsBuildRepository
from app.o3central.settings_service import O3CentralSettingsError, O3CentralSettingsService


o3central_api_bp = Blueprint("o3central_api", __name__, url_prefix="/api/o3central/v1")


@o3central_api_bp.before_request
def carregar_configuracao_o3central_api():
    try:
        O3CentralSettingsService.apply(current_app.config)
    except O3CentralSettingsError:
        return _erro("CONFIGURACAO_INVALIDA", "Configuração operacional do O3Central inválida.", 503)


def _erro(code, message, status):
    request_id = get_request_id()
    resposta = jsonify({
        "error": {"code": code, "message": message},
        "request_id": request_id,
    })
    resposta.status_code = status
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


def _autenticar_build_worker():
    esperado = current_app.config.get("O3CENTRAL_BUILD_WORKER_TOKEN")
    recebido = request.headers.get("Authorization", "")
    partes = recebido.split(" ", 1)
    if not esperado:
        return _erro("WORKER_NAO_CONFIGURADO", "Worker de build não configurado.", 503)
    if (len(partes) != 2 or partes[0].lower() != "bearer"
            or not hmac.compare_digest(partes[1].strip(), str(esperado))):
        return _erro("CREDENCIAL_INVALIDA", "Credencial inválida.", 401)
    if not request.is_secure and not current_app.testing:
        return _erro("HTTPS_OBRIGATORIO", "Esta operação exige conexão HTTPS.", 400)
    return None


@o3central_api_bp.route("/build-worker/jobs/claim", methods=["POST"])
def reivindicar_build_windows():
    falha = _autenticar_build_worker()
    if falha:
        return falha
    dados = request.get_json(silent=True) or {}
    worker_id = str(dados.get("worker_id") or "").strip()
    if not worker_id or len(worker_id) > 120 or not all(c.isalnum() or c in "-_" for c in worker_id):
        return _erro("CAMPO_INVALIDO", "Identificação do worker inválida.", 400)
    try:
        job = O3CentralWindowsBuildService.reivindicar(worker_id, current_app.config)
    except O3CentralWindowsBuildError:
        current_app.logger.exception("Windows build worker could not claim a job")
        return _erro("BUILD_INDISPONIVEL", "Não foi possível obter um trabalho de build.", 503)
    resposta = jsonify({"job": job})
    resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    resposta.headers["Pragma"] = "no-cache"
    return resposta


@o3central_api_bp.route("/build-worker/jobs/<int:job_id>/complete", methods=["POST"])
def concluir_build_windows(job_id):
    falha = _autenticar_build_worker()
    if falha:
        return falha
    if request.content_length and request.content_length > O3CentralWindowsBuildService.MAX_EXE_BYTES + 128 * 1024:
        return _erro("ARQUIVO_MUITO_GRANDE", "Instalador excede o limite permitido.", 413)
    worker_id = str(request.form.get("worker_id") or "").strip()
    job = O3CentralWindowsBuildRepository.buscar_job_worker(job_id, worker_id)
    if not job or job.get("status") != "EM_BUILD":
        return _erro("BUILD_NAO_ENCONTRADO", "Trabalho indisponível.", 404)
    if (job.get("ticket_status") != "ATIVO" or job.get("gateway_status") == "REVOGADO"
            or job.get("expires_at") <= datetime.now()):
        O3CentralWindowsBuildRepository.falhar_job(job_id, worker_id, "TICKET_INDISPONIVEL")
        return _erro("TICKET_INDISPONIVEL", "O ticket expirou ou foi revogado.", 409)
    arquivo = request.files.get("file")
    if not arquivo:
        return _erro("ARQUIVO_OBRIGATORIO", "Arquivo do instalador não recebido.", 400)
    try:
        manifesto_texto = request.form.get("manifest") or ""
        if len(manifesto_texto) > 32768:
            raise O3CentralWindowsBuildError("Manifesto do build excede o tamanho permitido.")
        manifesto = json.loads(manifesto_texto)
        resultado = O3CentralWindowsBuildService.salvar_resultado(
            job, worker_id, arquivo, manifesto, current_app.config,
        )
    except (ValueError, O3CentralWindowsBuildError, json.JSONDecodeError) as erro:
        O3CentralWindowsBuildRepository.falhar_job(job_id, worker_id, "ARTEFATO_INVALIDO")
        return _erro("ARTEFATO_INVALIDO", str(erro)[:240], 400)
    resposta = jsonify(resultado)
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@o3central_api_bp.route("/build-worker/jobs/<int:job_id>/fail", methods=["POST"])
def falhar_build_windows(job_id):
    falha = _autenticar_build_worker()
    if falha:
        return falha
    dados = request.get_json(silent=True) or {}
    worker_id = str(dados.get("worker_id") or "").strip()
    codigo = str(dados.get("error_code") or "BUILD_FAILED").upper()
    if not worker_id or not codigo.isascii() or not codigo.replace("_", "").isalnum():
        return _erro("CAMPO_INVALIDO", "Dados de falha inválidos.", 400)
    job = O3CentralWindowsBuildRepository.buscar_job_worker(job_id, worker_id)
    if not job or job.get("status") != "EM_BUILD":
        return _erro("BUILD_NAO_ENCONTRADO", "Trabalho indisponível.", 404)
    retry = bool(job.get("ticket_status") == "ATIVO" and job.get("gateway_status") != "REVOGADO"
                 and int(job.get("tentativas", 0)) < 3)
    O3CentralWindowsBuildRepository.falhar_job(job_id, worker_id, codigo, retry=retry)
    resposta = jsonify({"status": "REAGENDADO" if retry else "FALHA"})
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@o3central_api_bp.errorhandler(O3CentralApiValidationError)
def tratar_validacao(erro):
    return _erro(erro.code, str(erro), erro.status)


@o3central_api_bp.route("/health")
def health():
    resposta = jsonify({
        "service": "o3central",
        "version": obter_versao_aplicacao(),
        "status": "ok",
    })
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@o3central_api_bp.route("/install/pfsense/<string:sha256>/package")
def baixar_pacote_pfsense(sha256):
    diretorio = Path(current_app.config["O3CENTRAL_ARTIFACT_PATH"])
    artifact = O3CentralPfsenseArtifactService.buscar_sha(sha256, diretorio)
    if not artifact:
        abort(404)
    arquivo = diretorio / Path(artifact["stored_name"]).name
    if not arquivo.is_file() or arquivo.is_symlink():
        abort(404)
    resposta = send_file(
        arquivo, as_attachment=True, download_name="o3cloudcentral-pfsense.pkg",
        mimetype="application/octet-stream", conditional=True,
    )
    resposta.headers["Cache-Control"] = "public, max-age=300"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    resposta.headers["X-Artifact-SHA256"] = artifact["sha256"]
    return resposta


def _enroll(tipo):
    try:
        if not request.is_secure and not current_app.testing:
            raise O3CentralApiValidationError(
                "HTTPS_OBRIGATORIO", "Enrollment exige conexão HTTPS.", 400
            )
        payload = O3CentralApiService.validar_json(request)
        conteudo, status = O3CentralApiService.enroll(
            tipo, payload, request.headers.get("Idempotency-Key"), request.remote_addr,
            current_app.config, current_app.config.get("PUBLIC_BASE_URL"),
        )
        resposta = jsonify(conteudo)
        resposta.status_code = status
        resposta.headers["Cache-Control"] = "no-store"
        return resposta
    except O3CentralApiValidationError:
        raise
    except Exception:
        current_app.logger.exception("O3Central enrollment failed")
        return _erro("DEPENDENCIA_INDISPONIVEL", "Enrollment temporariamente indisponível.", 503)


@o3central_api_bp.route("/enroll/gateway", methods=["POST"])
def enroll_gateway():
    return _enroll("gateway")


@o3central_api_bp.route("/enroll/agent", methods=["POST"])
def enroll_agent():
    return _enroll("agent")


def _plano_controle(processador):
    try:
        if not request.is_secure and not current_app.testing:
            raise O3CentralApiValidationError(
                "HTTPS_OBRIGATORIO", "Esta operação exige conexão HTTPS.", 400
            )
        payload = O3CentralApiService.validar_json(request)
        conteudo = processador(payload, request.headers.get("Authorization"))
        resposta = jsonify(conteudo)
        resposta.headers["Cache-Control"] = "no-store"
        return resposta
    except O3CentralApiValidationError:
        raise
    except Exception:
        current_app.logger.exception("O3Central control plane request failed")
        return _erro("DEPENDENCIA_INDISPONIVEL", "Serviço temporariamente indisponível.", 503)


@o3central_api_bp.route("/gateway/sync", methods=["POST"])
def gateway_sync():
    return _plano_controle(O3CentralApiService.sincronizar_gateway)


@o3central_api_bp.route("/agent/policy", methods=["POST"])
def agent_policy():
    return _plano_controle(O3CentralApiService.politica_agente)
