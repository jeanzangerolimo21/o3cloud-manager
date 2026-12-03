import hashlib
import ipaddress
import secrets
from datetime import datetime
from urllib.parse import urlsplit

from app.repositories.o3central_repository import O3CentralRepository


class O3CentralService:
    repository = O3CentralRepository
    STATUS = ("PENDENTE", "ATIVO", "OFFLINE", "REVOGADO", "ERRO")
    ORIGENS_SERVICO = ("MANUAL", "PROXMOX")
    TIPOS_SERVICO = ("WEB", "SSH", "RDP", "BANCO", "TCP")
    STATUS_TERMINAL = ("CADASTRADO", "ATIVO", "OFFLINE", "REVOGADO", "ERRO")
    TIPOS_TICKET = ("GATEWAY", "GATEWAY_UPDATE", "GATEWAY_REINSTALL", "AGENT_LINK")
    PLATAFORMAS_TICKET = ("WINDOWS", "LINUX")
    STATUS_TICKET = ("ATIVO", "EXPIRADO", "REVOGADO", "CONSUMIDO")

    @classmethod
    def processar_jobs_operacionais(cls):
        return cls.repository.processar_jobs_operacionais()

    @classmethod
    def contexto_index(cls, filtros=None):
        filtros = filtros or {}
        return {
            "dashboard": cls.repository.dashboard() or {},
            "gateways": cls.repository.listar_gateways(filtros.get("cliente_id"), filtros.get("status")),
            "clientes": cls.repository.listar_clientes_ativos(),
            "status_options": cls.STATUS,
            "filtros": filtros,
        }

    @classmethod
    def contexto_form(cls, cliente_id=None):
        return {
            "clientes": cls.repository.listar_clientes_ativos(),
            "ambientes": cls.repository.listar_ambientes_gateway(),
        }

    @classmethod
    def criar_gateway(cls, dados, usuario_email):
        payload = cls._normalizar_gateway(dados)
        payload["usuario_email"] = usuario_email
        if payload.get("ambiente_id") and not cls.repository.ambiente_pertence_cliente(
                payload["ambiente_id"], payload["cliente_id"]):
            raise ValueError("O ambiente selecionado não pertence ao cliente informado.")
        return cls.repository.inserir_gateway(payload, payload.pop("redes"))

    @classmethod
    def atualizar_gateway(cls, gateway_id, dados, usuario_email):
        gateway = cls.repository.buscar_gateway(gateway_id)
        if not gateway:
            raise ValueError("Gateway não encontrado.")
        if gateway.get("status") == "REVOGADO":
            raise ValueError("Não é possível editar um gateway revogado.")
        nome = str(dados.get("nome") or "").strip()
        if not nome or len(nome.encode("utf-8")) > 150:
            raise ValueError("Informe um nome de gateway com até 150 bytes.")
        ambiente_id = cls._inteiro(dados.get("ambiente_id"))
        if ambiente_id and not cls.repository.ambiente_pertence_cliente(
                ambiente_id, gateway["cliente_id"]):
            raise ValueError("O ambiente selecionado não pertence ao cliente deste gateway.")
        endpoint = cls._endpoint(dados.get("endpoint_publico"), "Endereço público")
        escuta = cls._endpoint(dados.get("endereco_escuta") or endpoint, "Endereço de escuta")
        portal = str(dados.get("portal_url") or "").strip().rstrip("/")
        if portal:
            parsed = urlsplit(portal)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("A URL do portal deve ser HTTPS e não pode conter credenciais.")
        redes = cls._redes(dados.get("redes"))
        if not redes:
            raise ValueError("Informe pelo menos uma rede interna autorizada.")
        atualizado = cls.repository.atualizar_conexao_gateway(gateway_id, {
            "nome": nome,
            "ambiente_id": ambiente_id,
            "endpoint_publico": endpoint,
            "endereco_escuta": escuta,
            "portal_url": portal or None,
            "redes": redes,
        }, usuario_email)
        if not atualizado:
            raise ValueError("Gateway não encontrado ou revogado.")

    @classmethod
    def contexto_servico_form(cls, gateway, dados=None):
        dados = dados or {}
        ambiente_id = cls._inteiro(dados.get("ambiente_id")) or gateway.get("ambiente_id")
        return {
            "gateway": gateway,
            "servico": dados,
            "ambientes": cls.repository.listar_ambientes_cliente(gateway["cliente_id"]),
            "recursos_proxmox": cls.repository.listar_recursos_proxmox(
                ambiente_id, gateway["cliente_id"]
            ) if ambiente_id else [],
            "origens": cls.ORIGENS_SERVICO,
            "tipos": cls.TIPOS_SERVICO,
        }

    @classmethod
    def criar_servico(cls, gateway_id, dados, usuario_email):
        gateway = cls.repository.buscar_gateway(gateway_id)
        if not gateway:
            raise ValueError("Gateway não encontrado.")
        if gateway.get("status") == "REVOGADO":
            raise ValueError("Não é possível cadastrar serviços em um gateway revogado.")
        payload = cls._normalizar_servico(dados, gateway)
        payload["usuario_email"] = usuario_email
        if cls.repository.porta_local_em_uso(gateway_id, payload["porta_local"]):
            raise ValueError("A porta local informada já está em uso neste gateway.")
        return cls.repository.inserir_servico(payload)

    @classmethod
    def atualizar_servico(cls, servico_id, dados, usuario_email):
        servico = cls.repository.buscar_servico(servico_id)
        if not servico:
            raise ValueError("Serviço publicado não encontrado.")
        gateway = cls.repository.buscar_gateway(servico["gateway_id"])
        if not gateway or gateway.get("status") == "REVOGADO":
            raise ValueError("Não é possível editar serviço de um gateway revogado.")
        payload = cls._normalizar_servico(dados, gateway)
        payload["usuario_email"] = usuario_email
        if cls.repository.porta_local_em_uso(
                gateway["id"], payload["porta_local"], excluir_servico_id=servico_id):
            raise ValueError("A porta local informada já está em uso neste gateway.")
        atualizado = cls.repository.atualizar_servico(servico_id, payload, usuario_email)
        if not atualizado:
            raise ValueError("Serviço publicado não encontrado ou inativo.")
        return servico

    @classmethod
    def contexto_terminais(cls, filtros=None):
        filtros = filtros or {}
        return {
            "terminais": cls.repository.listar_terminais(
                filtros.get("cliente_id"), filtros.get("status")
            ),
            "clientes": cls.repository.listar_clientes_ativos(),
            "status_options": cls.STATUS_TERMINAL,
            "filtros": filtros,
        }

    @classmethod
    def contexto_terminal(cls, terminal_id):
        terminal = cls.repository.buscar_terminal(terminal_id)
        if not terminal:
            return None
        return {
            "terminal": terminal,
            "servicos_disponiveis": cls.repository.listar_servicos_gateway(terminal["gateway_id"]),
            "servicos_selecionados": {item["id"] for item in terminal.get("servicos", [])},
        }

    @classmethod
    def atualizar_concessoes_terminal(cls, terminal_id, valores, usuario_email):
        ids = []
        for valor in valores:
            numero = cls._inteiro(valor)
            if not numero:
                raise ValueError("A seleção contém um serviço inválido.")
            if numero not in ids:
                ids.append(numero)
        return cls.repository.atualizar_concessoes_terminal(terminal_id, ids, usuario_email)

    @classmethod
    def contexto_tickets(cls, filtros=None):
        filtros = filtros or {}
        return {
            "tickets": cls.repository.listar_tickets(filtros.get("gateway_id"), filtros.get("status")),
            "gateways": cls.repository.listar_gateways(),
            "gateways_revogados": cls.repository.listar_gateways(status="REVOGADO"),
            "status_options": cls.STATUS_TICKET,
            "filtros": filtros,
        }

    @classmethod
    def contexto_ticket_form(cls, dados=None):
        # Preserve MultiDict (including an empty request.args), since the form
        # template reads repeated fields with getlist().
        if dados is None:
            dados = {}
        gateway_id = cls._inteiro(dados.get("gateway_id"))
        return {
            "ticket_form": dados,
            "gateways": cls.repository.listar_gateways(),
            "servicos": cls.repository.listar_servicos_gateway(gateway_id) if gateway_id else [],
            "tipos": cls.TIPOS_TICKET,
            "plataformas": cls.PLATAFORMAS_TICKET,
        }

    @classmethod
    def criar_ticket(cls, dados, usuario_email, agora=None):
        ticket = cls.criar_tickets(dados, usuario_email, agora)[0]
        return ticket["id"], ticket["token"]

    @classmethod
    def criar_tickets(cls, dados, usuario_email, agora=None):
        agora = agora or datetime.now()
        gateway_id = cls._inteiro(dados.get("gateway_id"))
        gateway = cls.repository.buscar_gateway(gateway_id) if gateway_id else None
        if not gateway:
            raise ValueError("Selecione um gateway válido.")
        if gateway.get("status") == "REVOGADO":
            raise ValueError("Não é possível criar tickets para um gateway revogado.")
        tipo = str(dados.get("tipo") or "").strip().upper()
        if tipo not in cls.TIPOS_TICKET:
            raise ValueError("Tipo de ticket inválido.")
        plataformas = []
        if tipo == "AGENT_LINK":
            valores = dados.getlist("plataformas") if hasattr(dados, "getlist") else dados.get("plataformas", [])
            if isinstance(valores, str):
                valores = [valores]
            if not valores and dados.get("plataforma"):
                valores = [dados.get("plataforma")]
            plataformas = list(dict.fromkeys(str(item).strip().upper() for item in valores))
            if not plataformas or any(item not in cls.PLATAFORMAS_TICKET for item in plataformas):
                raise ValueError("Selecione pelo menos uma plataforma válida.")
        else:
            plataformas = [None]
        try:
            expires_at = datetime.fromisoformat(str(dados.get("expires_at") or ""))
        except ValueError as erro:
            raise ValueError("Informe uma validade válida para o ticket.") from erro
        if expires_at <= agora:
            raise ValueError("A validade do ticket deve estar no futuro.")
        max_instalacoes = cls._inteiro(dados.get("max_instalacoes"))
        if not max_instalacoes or max_instalacoes > 100:
            raise ValueError("O limite de instalações deve estar entre 1 e 100.")
        servicos_ids = cls._ids(dados.getlist("servicos_ids") if hasattr(dados, "getlist") else dados.get("servicos_ids", []))
        if tipo == "AGENT_LINK" and not servicos_ids:
            raise ValueError("Selecione pelo menos um serviço para o ticket de agente.")
        if tipo != "AGENT_LINK" and servicos_ids:
            raise ValueError("Somente tickets de agente podem conter serviços.")
        resultado = []
        payloads = []
        for plataforma in plataformas:
            token = secrets.token_urlsafe(32)
            resultado.append({"token": token, "plataforma": plataforma})
            payloads.append({
                "gateway_id": gateway["id"], "cliente_id": gateway["cliente_id"],
                "tipo": tipo, "plataforma": plataforma, "expires_at": expires_at,
                "max_instalacoes": max_instalacoes,
                "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
                "usuario_email": usuario_email,
            })
        ticket_ids = (
            [cls.repository.inserir_ticket(payloads[0], servicos_ids)]
            if len(payloads) == 1 else cls.repository.inserir_tickets(payloads, servicos_ids)
        )
        for item, ticket_id in zip(resultado, ticket_ids):
            item["id"] = ticket_id
        return resultado

    @classmethod
    def revogar_ticket(cls, ticket_id):
        if not cls.repository.buscar_ticket(ticket_id):
            raise ValueError("Ticket não encontrado.")
        if not cls.repository.revogar_ticket(ticket_id):
            raise ValueError("O ticket não está ativo ou já expirou.")

    @classmethod
    def _ids(cls, valores):
        ids = []
        for valor in valores or []:
            numero = cls._inteiro(valor)
            if not numero:
                raise ValueError("A seleção contém um serviço inválido.")
            if numero not in ids:
                ids.append(numero)
        return ids

    @classmethod
    def _normalizar_servico(cls, dados, gateway):
        origem = str(dados.get("origem") or "MANUAL").strip().upper()
        tipo = str(dados.get("tipo") or "TCP").strip().upper()
        nome = str(dados.get("nome") or "").strip()
        ambiente_id = cls._inteiro(dados.get("ambiente_id"))
        proxmox_id = cls._inteiro(dados.get("proxmox_inventory_id"))
        if origem not in cls.ORIGENS_SERVICO:
            raise ValueError("Origem do serviço inválida.")
        if tipo not in cls.TIPOS_SERVICO:
            raise ValueError("Tipo do serviço inválido.")
        if not nome or len(nome.encode("utf-8")) > 120:
            raise ValueError("Informe um nome de serviço com até 120 bytes.")
        if ambiente_id and not cls.repository.ambiente_pertence_cliente(
                ambiente_id, gateway["cliente_id"]):
            raise ValueError("O ambiente selecionado não pertence ao cliente do gateway.")
        recurso = None
        if origem == "PROXMOX":
            if not ambiente_id or not proxmox_id:
                raise ValueError("Selecione o ambiente e a VM de origem do Proxmox.")
            recurso = cls.repository.buscar_recurso_proxmox_vinculado(
                proxmox_id, ambiente_id, gateway["cliente_id"]
            )
            if not recurso:
                raise ValueError("A VM selecionada não está vinculada ao ambiente e cliente informados.")
        elif proxmox_id:
            raise ValueError("Uma VM do Proxmox só pode ser vinculada à origem Proxmox.")
        try:
            ip_destino = ipaddress.ip_address(str(dados.get("ip_destino") or "").strip())
        except ValueError as erro:
            raise ValueError("Informe um IP de destino válido.") from erro
        redes = [ipaddress.ip_network(rede["cidr"], strict=False) for rede in gateway.get("redes", [])]
        if not any(ip_destino.version == rede.version and ip_destino in rede for rede in redes):
            raise ValueError("O IP de destino não pertence a uma rede autorizada do gateway.")
        porta_destino = cls._porta(dados.get("porta_destino"), "Porta de destino")
        porta_local = cls._porta(dados.get("porta_local"), "Porta local")
        snapshot = None
        if recurso:
            snapshot = {chave: recurso.get(chave) for chave in ("id", "nome", "vmid", "node", "tipo", "ips")}
        return {
            "gateway_id": gateway["id"],
            "cliente_id": gateway["cliente_id"],
            "ambiente_id": ambiente_id,
            "proxmox_inventory_id": recurso.get("id") if recurso else None,
            "origem": origem,
            "nome": nome,
            "ip_destino": str(ip_destino),
            "porta_destino": porta_destino,
            "porta_local": porta_local,
            "protocolo": "TCP",
            "tipo": tipo,
            "snapshot_origem": snapshot,
        }

    @classmethod
    def _normalizar_gateway(cls, dados):
        nome = str(dados.get("nome") or "").strip()
        cliente_id = cls._inteiro(dados.get("cliente_id"))
        ambiente_id = cls._inteiro(dados.get("ambiente_id"))
        if not cliente_id and ambiente_id:
            ambiente = cls.repository.buscar_cliente_principal_ambiente(ambiente_id)
            cliente_id = cls._inteiro(ambiente.get("cliente_id")) if ambiente else None
        endpoint = cls._endpoint(dados.get("endpoint_publico"), "Endereço público")
        escuta = cls._endpoint(dados.get("endereco_escuta") or endpoint, "Endereço de escuta")
        portal = str(dados.get("portal_url") or "").strip().rstrip("/")
        if not nome or len(nome.encode("utf-8")) > 150:
            raise ValueError("Informe um nome de gateway com até 150 bytes.")
        if not cliente_id:
            raise ValueError("Selecione um cliente ou um ambiente com cliente associado.")
        if portal:
            parsed = urlsplit(portal)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("A URL do portal deve ser HTTPS e não pode conter credenciais.")
        redes = cls._redes(dados.get("redes"))
        if not redes:
            raise ValueError("Informe pelo menos uma rede interna autorizada.")
        return {
            "nome": nome,
            "cliente_id": cliente_id,
            "ambiente_id": ambiente_id,
            "endpoint_publico": endpoint,
            "endereco_escuta": escuta,
            "portal_url": portal or None,
            "redes": redes,
        }

    @staticmethod
    def _endpoint(valor, rotulo):
        texto = str(valor or "").strip()
        if len(texto) > 320 or any(item in texto for item in ("/", "\\", "@", " ", "\r", "\n", "\t")):
            raise ValueError(f"{rotulo} inválido.")
        try:
            parsed = urlsplit("//" + texto)
            host = parsed.hostname
            porta = parsed.port
        except ValueError as erro:
            raise ValueError(f"{rotulo} deve usar o formato host:porta.") from erro
        if not host or porta is None or parsed.path or parsed.query or parsed.fragment:
            raise ValueError(f"{rotulo} deve usar o formato host:porta.")
        return texto

    @staticmethod
    def _redes(valor):
        itens = str(valor or "").replace(";", ",").replace("\n", ",").split(",")
        redes = []
        for item in itens:
            if not item.strip():
                continue
            try:
                rede = ipaddress.ip_network(item.strip(), strict=False)
            except ValueError as erro:
                raise ValueError(f"Rede interna inválida: {item.strip()}.") from erro
            if rede.prefixlen == 0:
                raise ValueError("Redes /0 não são permitidas.")
            canonical = str(rede)
            if canonical not in redes:
                redes.append(canonical)
        if len(redes) > 32:
            raise ValueError("Informe no máximo 32 redes internas.")
        return redes

    @staticmethod
    def _inteiro(valor):
        try:
            numero = int(valor)
            return numero if numero > 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _porta(valor, rotulo):
        try:
            porta = int(valor)
        except (TypeError, ValueError) as erro:
            raise ValueError(f"{rotulo} deve ser um número entre 1 e 65535.") from erro
        if not 1 <= porta <= 65535:
            raise ValueError(f"{rotulo} deve estar entre 1 e 65535.")
        return porta
