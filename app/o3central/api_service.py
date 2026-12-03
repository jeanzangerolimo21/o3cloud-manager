import hashlib
import ipaddress
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.o3central.pki_service import O3CentralPkiError, O3CentralPkiService
from app.repositories.o3central_repository import O3CentralRepository


class O3CentralApiValidationError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


class O3CentralApiService:
    repository = O3CentralRepository
    IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{16,128}$")
    MAX_JSON_BYTES = 128 * 1024

    @classmethod
    def validar_idempotency_key(cls, valor):
        chave = str(valor or "").strip()
        if not cls.IDEMPOTENCY_PATTERN.fullmatch(chave):
            raise O3CentralApiValidationError(
                "IDEMPOTENCY_KEY_INVALIDA",
                "Idempotency-Key deve conter entre 16 e 128 caracteres permitidos.",
            )
        return chave

    @staticmethod
    def hash_segredo(valor):
        return hashlib.sha256(str(valor or "").encode("utf-8")).hexdigest()

    @staticmethod
    def hash_requisicao(payload):
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def validar_json(cls, request):
        if request.content_length is not None and request.content_length > cls.MAX_JSON_BYTES:
            raise O3CentralApiValidationError(
                "CORPO_EXCEDIDO", "O corpo da requisição excede 128 KiB.", 413
            )
        if not request.is_json:
            raise O3CentralApiValidationError(
                "CONTENT_TYPE_INVALIDO", "Content-Type deve ser application/json.", 400
            )
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise O3CentralApiValidationError(
                "JSON_INVALIDO", "O corpo JSON deve ser um objeto.", 400
            )
        return payload

    @staticmethod
    def rejeitar_campos_desconhecidos(payload, permitidos):
        desconhecidos = sorted(set(payload) - set(permitidos))
        if desconhecidos:
            raise O3CentralApiValidationError(
                "CAMPOS_DESCONHECIDOS",
                "A requisição contém campos não reconhecidos.",
            )

    @classmethod
    def enroll(cls, tipo, payload, idempotency_key, ip_origem, config, base_url):
        if not base_url or not str(base_url).startswith("https://"):
            raise O3CentralApiValidationError(
                "CONFIGURACAO_INDISPONIVEL", "Enrollment temporariamente indisponível.", 503
            )
        permitidos = ({"ticket", "public_key", "agent_version", "hostname"}
                      if tipo == "gateway" else
                      {"ticket", "public_key", "agent_version", "hostname", "plataforma", "local_ip", "os"})
        cls.rejeitar_campos_desconhecidos(payload, permitidos)
        chave_idempotencia = cls.validar_idempotency_key(idempotency_key)
        ticket = cls._texto(payload.get("ticket"), "ticket", 40, 200)
        public_key = cls._texto(
            payload.get("public_key"), "public_key", 100, 4096,
            permitir_quebras_linha=True,
        )
        hostname = cls._texto(payload.get("hostname"), "hostname", 1, 253)
        agent_version = cls._texto(payload.get("agent_version"), "agent_version", 1, 40)
        token_hash = cls.hash_segredo(ticket)
        cls._rate_limit(ip_origem, token_hash)
        escopo = f"enroll:{tipo}"
        chave_hash = cls.hash_segredo(chave_idempotencia)
        requisicao_hash = cls.hash_requisicao(payload)
        agora = datetime.now(timezone.utc)
        reserva = cls.repository.reservar_idempotencia(
            escopo, chave_hash, requisicao_hash,
            (agora + timedelta(hours=24)).replace(tzinfo=None),
        )
        if not reserva["novo"]:
            if reserva["requisicao_hash"] != requisicao_hash:
                raise O3CentralApiValidationError(
                    "IDEMPOTENCIA_DIVERGENTE", "Idempotency-Key já utilizada com outro conteúdo.", 409
                )
            if reserva["status"] == "CONCLUIDO" and reserva.get("resposta_criptografada"):
                try:
                    bruto = O3CentralPkiService.descriptografar_resposta(
                        config.get("O3CENTRAL_IDEMPOTENCY_KEY"), reserva["resposta_criptografada"]
                    )
                except O3CentralPkiError as erro:
                    raise O3CentralApiValidationError(
                        "DEPENDENCIA_INDISPONIVEL", "Enrollment temporariamente indisponível.", 503
                    ) from erro
                return json.loads(bruto), int(reserva.get("http_status") or 201)
            raise O3CentralApiValidationError(
                "REQUISICAO_EM_PROCESSAMENTO", "Enrollment já está em processamento.", 409
            )
        try:
            contexto = cls.repository.buscar_contexto_ticket_token(token_hash)
            if not contexto:
                raise O3CentralApiValidationError("TICKET_INVALIDO", "Ticket inválido ou expirado.", 401)
            identidade_uuid = contexto["gateway_uuid"] if tipo == "gateway" else str(uuid4())
            certificado = O3CentralPkiService.emitir_identidade(
                config.get("O3CENTRAL_PKI_PATH"), public_key, identidade_uuid, tipo
            )
            token_maquina = secrets.token_urlsafe(32)
            identidade = {
                "uuid": identidade_uuid, "public_key": public_key,
                "token_hash": cls.hash_segredo(token_maquina), "hostname": hostname,
                "agent_version": agent_version,
                "certificate_pem": certificado["certificate_pem"],
                "public_key_fingerprint": certificado["public_key_fingerprint"],
                "certificate_fingerprint": certificado["fingerprint"],
                "certificate_serial": certificado["serial"],
                "certificate_expires_at": certificado["not_valid_after"].replace(tzinfo=None),
            }
            if tipo == "gateway":
                if contexto["tipo"] not in ("GATEWAY", "GATEWAY_UPDATE", "GATEWAY_REINSTALL"):
                    raise O3CentralApiValidationError("TICKET_INVALIDO", "Ticket inválido ou expirado.", 401)
                resposta = {
                    "gateway_id": contexto["gateway_uuid"], "token": token_maquina,
                    "certificate": certificado["certificate_pem"],
                    "ca_certificate": certificado["ca_certificate_pem"],
                    "endpoint": contexto["endpoint_publico"],
                    "listen_address": contexto["endereco_escuta"],
                    "sync_url": f"{base_url.rstrip('/')}/api/o3central/v1/gateway/sync",
                }
            else:
                if contexto["tipo"] != "AGENT_LINK":
                    raise O3CentralApiValidationError("TICKET_INVALIDO", "Ticket inválido ou expirado.", 401)
                plataforma = str(payload.get("plataforma") or "").strip().upper()
                if plataforma not in ("WINDOWS", "LINUX"):
                    raise O3CentralApiValidationError("PLATAFORMA_INVALIDA", "Plataforma inválida.", 400)
                identidade.update({
                    "plataforma": plataforma,
                    "local_ip": cls._ip_opcional(payload.get("local_ip")),
                    "os": cls._texto(payload.get("os"), "os", 0, 120, obrigatorio=False),
                    "servicos_esperados": [item["id"] for item in contexto.get("servicos", [])],
                })
                if contexto.get("gateway_status") != "ATIVO" or not contexto.get("host_public_key"):
                    raise O3CentralApiValidationError(
                        "GATEWAY_INDISPONIVEL", "Gateway indisponível para enrollment.", 409
                    )
                if not contexto.get("servicos"):
                    raise O3CentralApiValidationError("TICKET_INVALIDO", "Ticket inválido ou expirado.", 401)
                resposta = {
                    "device_id": identidade_uuid, "token": token_maquina,
                    "certificate": certificado["certificate_pem"],
                    "ca_certificate": certificado["ca_certificate_pem"],
                    "gateway": {"id": contexto["gateway_uuid"], "endpoint": contexto["endpoint_publico"],
                                "host_public_key": contexto["host_public_key"]},
                    "policy": {"schema_version": 1, "revision": 1,
                               "services": [cls._servico_api(item) for item in contexto["servicos"]]},
                }
            serializado = json.dumps(resposta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            cifrado = O3CentralPkiService.criptografar_resposta(
                config.get("O3CENTRAL_IDEMPOTENCY_KEY"), serializado
            )
            idempotencia = {
                "escopo": escopo, "chave_hash": chave_hash,
                "resposta_criptografada": cifrado, "http_status": 201,
            }
            if tipo == "gateway":
                cls.repository.consumir_ticket_gateway(token_hash, identidade, idempotencia)
            else:
                cls.repository.consumir_ticket_agente(token_hash, identidade, idempotencia)
            return resposta, 201
        except O3CentralApiValidationError:
            cls.repository.falhar_idempotencia(escopo, chave_hash)
            raise
        except O3CentralPkiError as erro:
            cls.repository.falhar_idempotencia(escopo, chave_hash)
            raise O3CentralApiValidationError(
                "DEPENDENCIA_INDISPONIVEL", "Enrollment temporariamente indisponível.", 503
            ) from erro
        except ValueError as erro:
            cls.repository.falhar_idempotencia(escopo, chave_hash)
            codigo = str(erro)
            status = 409 if codigo in ("IDENTIDADE_JA_CADASTRADA",) else 401
            mensagem = "Identidade já cadastrada." if status == 409 else "Ticket inválido ou expirado."
            raise O3CentralApiValidationError(codigo, mensagem, status) from erro
        except Exception:
            cls.repository.falhar_idempotencia(escopo, chave_hash)
            raise

    @classmethod
    def _rate_limit(cls, ip_origem, ticket_hash):
        agora = datetime.now(timezone.utc).replace(second=0, microsecond=0, tzinfo=None)
        expira = agora + timedelta(minutes=2)
        ip_hash = cls.hash_segredo(ip_origem or "desconhecido")
        permitido_ip = cls.repository.registrar_rate_limit("enroll:ip", ip_hash, agora, expira, 10)
        permitido_ticket = cls.repository.registrar_rate_limit("enroll:ticket", ticket_hash, agora, expira, 5)
        if not permitido_ip or not permitido_ticket:
            raise O3CentralApiValidationError(
                "LIMITE_EXCEDIDO", "Muitas tentativas de enrollment. Tente novamente mais tarde.", 429
            )

    @staticmethod
    def _texto(valor, campo, minimo, maximo, obrigatorio=True, permitir_quebras_linha=False):
        texto = str(valor or "").strip()
        controles_invalidos = any(
            ord(caractere) < 32
            and not (permitir_quebras_linha and caractere in "\r\n")
            for caractere in texto
        )
        if (obrigatorio and len(texto) < minimo) or len(texto) > maximo or controles_invalidos:
            raise O3CentralApiValidationError("CAMPO_INVALIDO", f"Campo {campo} inválido.", 400)
        return texto or None

    @staticmethod
    def _ip_opcional(valor):
        if not valor:
            return None
        try:
            return str(ipaddress.ip_address(str(valor).strip()))
        except ValueError as erro:
            raise O3CentralApiValidationError("IP_INVALIDO", "IP local inválido.", 400) from erro

    @staticmethod
    def _servico_api(item):
        return {
            "id": item["uuid"], "name": item["nome"], "destination_ip": item["ip_destino"],
            "destination_port": item["porta_destino"], "local_port": item["porta_local"],
            "protocol": item["protocolo"], "type": item["tipo"],
        }

    @classmethod
    def sincronizar_gateway(cls, payload, authorization):
        cls.rejeitar_campos_desconhecidos(payload, {
            "policy_revision", "agent_version", "status", "terminals_total", "sessions_total"
        })
        gateway = cls._autenticar_maquina("gateway", authorization)
        cls._rate_identidade("gateway:sync", gateway["uuid"], 12)
        resumo = {
            "policy_revision": cls._inteiro_limitado(payload.get("policy_revision", 0), "policy_revision", 0, 2**63 - 1),
            "agent_version": cls._texto(payload.get("agent_version"), "agent_version", 1, 40),
            "status": cls._texto(payload.get("status"), "status", 1, 30),
            "terminals_total": cls._inteiro_limitado(payload.get("terminals_total", 0), "terminals_total", 0, 1000000),
            "sessions_total": cls._inteiro_limitado(payload.get("sessions_total", 0), "sessions_total", 0, 1000000),
        }
        try:
            resultado = cls.repository.sincronizar_gateway(gateway["id"], resumo)
        except ValueError as erro:
            raise O3CentralApiValidationError("IDENTIDADE_INVALIDA", "Identidade inválida.", 401) from erro
        estado = resultado["gateway"]
        return {
            "schema_version": 1,
            "revision": estado["policy_revision"],
            "sync_interval_seconds": 60,
            "jitter_seconds": secrets.randbelow(16),
            "networks": resultado["networks"],
            "services": resultado["services"],
            "terminals": resultado.get("terminals", []),
        }

    @classmethod
    def politica_agente(cls, payload, authorization):
        cls.rejeitar_campos_desconhecidos(payload, {"device_id", "agent_version", "status", "local_ip"})
        terminal = cls._autenticar_maquina("agent", authorization)
        device_id = cls._texto(payload.get("device_id"), "device_id", 1, 64)
        if device_id != terminal["uuid"]:
            raise O3CentralApiValidationError("IDENTIDADE_INVALIDA", "Identidade inválida.", 401)
        cls._rate_identidade("agent:policy", terminal["uuid"], 30)
        agent_version = cls._texto(
            payload.get("agent_version"), "agent_version", 0, 40, obrigatorio=False
        )
        local_ip = cls._ip_opcional(payload.get("local_ip"))
        cls._texto(payload.get("status"), "status", 0, 30, obrigatorio=False)
        try:
            resultado = cls.repository.politica_terminal(terminal["id"], agent_version, local_ip)
        except ValueError as erro:
            raise O3CentralApiValidationError("IDENTIDADE_INVALIDA", "Identidade inválida.", 401) from erro
        item = resultado["terminal"]
        return {
            "schema_version": 1,
            "revision": item["policy_revision"],
            "poll_interval_seconds": 60,
            "jitter_seconds": secrets.randbelow(16),
            "gateway": {
                "id": item["gateway_uuid"], "endpoint": item["endpoint_publico"],
                "host_public_key": item["host_public_key"],
            },
            "services": resultado["services"],
        }

    @classmethod
    def _autenticar_maquina(cls, tipo, authorization):
        cabecalho = str(authorization or "")
        partes = cabecalho.split(" ", 1)
        if len(partes) != 2 or partes[0].lower() != "bearer" or not partes[1].strip():
            raise O3CentralApiValidationError("CREDENCIAL_INVALIDA", "Credencial inválida.", 401)
        token = partes[1].strip()
        if len(token) < 40 or len(token) > 200:
            raise O3CentralApiValidationError("CREDENCIAL_INVALIDA", "Credencial inválida.", 401)
        token_hash = cls.hash_segredo(token)
        identidade = (cls.repository.autenticar_gateway(token_hash) if tipo == "gateway"
                      else cls.repository.autenticar_terminal(token_hash))
        if not identidade:
            raise O3CentralApiValidationError("CREDENCIAL_INVALIDA", "Credencial inválida.", 401)
        return identidade

    @classmethod
    def _rate_identidade(cls, escopo, identidade, limite):
        agora = datetime.now(timezone.utc).replace(second=0, microsecond=0, tzinfo=None)
        permitido = cls.repository.registrar_rate_limit(
            escopo, cls.hash_segredo(identidade), agora, agora + timedelta(minutes=2), limite
        )
        if not permitido:
            raise O3CentralApiValidationError(
                "LIMITE_EXCEDIDO", "Muitas requisições. Tente novamente mais tarde.", 429
            )

    @staticmethod
    def _inteiro_limitado(valor, campo, minimo, maximo):
        try:
            numero = int(valor)
        except (TypeError, ValueError) as erro:
            raise O3CentralApiValidationError("CAMPO_INVALIDO", f"Campo {campo} inválido.", 400) from erro
        if numero < minimo or numero > maximo:
            raise O3CentralApiValidationError("CAMPO_INVALIDO", f"Campo {campo} inválido.", 400)
        return numero
