import json
import time
from urllib.parse import urlparse

import requests

from app.repositories.base_repository import BaseRepository


class AuditoriaRetencaoService:
    PORTA_PADRAO = 6514

    @classmethod
    def processar(cls, limite=100):
        config = BaseRepository.fetch_one("SELECT * FROM config_auditoria_retencao WHERE id=1") or {}
        if config.get("destino") != "EXTERNO":
            dias = int(config.get("retencao_dias") or 30)
            auth = BaseRepository.execute_delete_count(
                "DELETE FROM auth_auditoria WHERE created_at < DATE_SUB(NOW(), INTERVAL %s DAY)", (dias,)
            )
            cofre = BaseRepository.execute_delete_count(
                "DELETE FROM implantacao_cofre_senhas_auditoria WHERE created_at < DATE_SUB(NOW(), INTERVAL %s DAY)", (dias,)
            )
            wiki = BaseRepository.execute_delete_count(
                "DELETE FROM wiki_audit_logs WHERE created_at < DATE_SUB(NOW(), INTERVAL %s DAY)", (dias,)
            )
            return {"enviados": 0, "removidos": auth + cofre + wiki, "destino": "LOCAL"}

        endpoint = cls._validar_endpoint(config.get("endpoint_externo"))
        limite = max(1, min(int(limite or 100), 1000))
        auth = BaseRepository.fetch_all(
            """SELECT id,usuario_email,acao,entidade,entidade_id,detalhes,ip_origem,user_agent,created_at
               FROM auth_auditoria WHERE external_sent_at IS NULL ORDER BY id LIMIT %s""", (limite,)
        )
        cofre = BaseRepository.fetch_all(
            """SELECT id,usuario_email,acao,cofre_senha_id,detalhe,ip_origem,created_at
               FROM implantacao_cofre_senhas_auditoria WHERE external_sent_at IS NULL ORDER BY id LIMIT %s""", (limite,)
        )
        wiki = BaseRepository.fetch_all(
            """SELECT id,actor_user_id,action,entity_type,entity_id,version_id,metadata,created_at
               FROM wiki_audit_logs WHERE external_sent_at IS NULL ORDER BY id LIMIT %s""", (limite,)
        )
        eventos = [("auth", row) for row in auth] + [("cofre", row) for row in cofre] + [("wiki", row) for row in wiki]
        eventos.sort(key=lambda item: (item[1].get("created_at"), item[0], item[1].get("id")))
        eventos = eventos[:limite]
        enviados = 0
        for tipo, row in eventos:
            payload = cls._formatar_evento(tipo, row)
            response = requests.post(endpoint, json=payload, headers={"X-Requested-By": "O3Cloud Manager"},
                                     timeout=(4, 12), allow_redirects=False)
            if not 200 <= response.status_code < 300:
                raise RuntimeError(f"Receptor GELF respondeu HTTP {response.status_code}.")
            tabela = {"auth": "auth_auditoria", "cofre": "implantacao_cofre_senhas_auditoria", "wiki": "wiki_audit_logs"}[tipo]
            BaseRepository.execute(
                f"UPDATE {tabela} SET external_sent_at=NOW() WHERE id=%s AND external_sent_at IS NULL",
                (row["id"],),
            )
            enviados += 1

        # Mantém apenas uma janela curta para diagnóstico local. A cópia externa
        # foi aceita pelo endpoint HTTP antes de marcar external_sent_at.
        auth_removidos = BaseRepository.execute_delete_count(
            "DELETE FROM auth_auditoria WHERE external_sent_at IS NOT NULL AND created_at < DATE_SUB(NOW(), INTERVAL 1 DAY)"
        )
        cofre_removidos = BaseRepository.execute_delete_count(
            "DELETE FROM implantacao_cofre_senhas_auditoria WHERE external_sent_at IS NOT NULL AND created_at < DATE_SUB(NOW(), INTERVAL 1 DAY)"
        )
        wiki_removidos = BaseRepository.execute_delete_count(
            "DELETE FROM wiki_audit_logs WHERE external_sent_at IS NOT NULL AND created_at < DATE_SUB(NOW(), INTERVAL 1 DAY)"
        )
        return {"enviados": enviados, "removidos": auth_removidos + cofre_removidos + wiki_removidos, "destino": "EXTERNO"}

    @staticmethod
    def _validar_endpoint(endpoint):
        texto = (endpoint or "").strip()
        parsed = urlparse(texto)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Destino GELF inválido; informe uma URL HTTPS sem credenciais embutidas.")
        return texto

    @staticmethod
    def _formatar_evento(tipo, row):
        created = row.get("created_at")
        timestamp = created.timestamp() if hasattr(created, "timestamp") else time.time()
        identificador = f"{tipo}:{row['id']}"
        dados = {key: value.isoformat() if hasattr(value, "isoformat") else value for key, value in row.items()}
        mensagem = json.dumps({"event_id": identificador, "event_type": tipo, "event": dados},
                              ensure_ascii=False, default=str)
        return {
            "version": "1.1",
            "host": "o3cloud-manager",
            "short_message": f"Auditoria O3Cloud {tipo} {identificador}",
            "full_message": mensagem,
            "timestamp": timestamp,
            "level": 6,
            "_o3_event_id": identificador,
            "_o3_event_type": tipo,
        }
