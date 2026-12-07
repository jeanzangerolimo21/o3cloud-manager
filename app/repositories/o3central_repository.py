import json
import hmac

from app.repositories.base_repository import BaseRepository


class O3CentralRepository(BaseRepository):
    @classmethod
    def dashboard(cls):
        return cls.fetch_one("""
            SELECT
                COUNT(*) AS gateways_total,
                SUM(CASE WHEN status = 'ATIVO' THEN 1 ELSE 0 END) AS gateways_ativos,
                SUM(CASE WHEN status = 'OFFLINE' THEN 1 ELSE 0 END) AS gateways_offline,
                SUM(CASE WHEN status = 'PENDENTE' THEN 1 ELSE 0 END) AS gateways_pendentes,
                (SELECT COUNT(*) FROM o3central_servicos WHERE ativo = 1) AS servicos_total,
                (SELECT COUNT(*) FROM o3central_terminais WHERE revogado_at IS NULL) AS terminais_total,
                (SELECT COUNT(*) FROM o3central_tickets WHERE status = 'ATIVO' AND expires_at > NOW()) AS tickets_ativos
            FROM o3central_gateways
            WHERE ativo = 1
        """)

    @classmethod
    def listar_gateways(cls, cliente_id=None, status=None):
        filtros = ["g.ativo = 1"]
        params = []
        if cliente_id:
            filtros.append("g.cliente_id = %s")
            params.append(cliente_id)
        if status:
            filtros.append("g.status = %s")
            params.append(status)
        return cls.fetch_all(f"""
            SELECT g.*, c.nome_fantasia AS cliente_nome, a.nome AS ambiente_nome,
                   COUNT(DISTINCT r.id) AS redes_total,
                   COUNT(DISTINCT s.id) AS servicos_total,
                   COUNT(DISTINCT t.id) AS terminais_total
            FROM o3central_gateways g
            JOIN clientes c ON c.id = g.cliente_id
            LEFT JOIN ambientes a ON a.id = g.ambiente_id
            LEFT JOIN o3central_gateway_redes r ON r.gateway_id = g.id AND r.ativo = 1
            LEFT JOIN o3central_servicos s ON s.gateway_id = g.id AND s.ativo = 1
            LEFT JOIN o3central_terminais t ON t.gateway_id = g.id AND t.revogado_at IS NULL
            WHERE {' AND '.join(filtros)}
            GROUP BY g.id, c.nome_fantasia, a.nome
            ORDER BY c.nome_fantasia, g.nome
        """, tuple(params))

    @classmethod
    def buscar_gateway(cls, gateway_id):
        gateway = cls.fetch_one("""
            SELECT g.*, c.nome_fantasia AS cliente_nome, a.nome AS ambiente_nome
            FROM o3central_gateways g
            JOIN clientes c ON c.id = g.cliente_id
            LEFT JOIN ambientes a ON a.id = g.ambiente_id
            WHERE g.id = %s AND g.ativo = 1
        """, (gateway_id,))
        if gateway:
            gateway["redes"] = cls.fetch_all(
                "SELECT id, uuid, cidr FROM o3central_gateway_redes WHERE gateway_id=%s AND ativo=1 ORDER BY cidr",
                (gateway_id,),
            )
        return gateway

    @classmethod
    def revogar_gateway(cls, gateway_id, usuario_email):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, cliente_id, nome, status
                FROM o3central_gateways
                WHERE id=%s AND ativo=1
                FOR UPDATE
            """, (gateway_id,))
            gateway = cursor.fetchone()
            if not gateway or gateway["status"] == "REVOGADO":
                conn.rollback()
                return None
            cursor.execute("""
                UPDATE o3central_gateways
                SET status='REVOGADO', gateway_token_hash=NULL,
                    policy_revision=policy_revision+1, updated_by=%s
                WHERE id=%s AND ativo=1 AND status<>'REVOGADO'
            """, (usuario_email, gateway_id))
            if cursor.rowcount != 1:
                conn.rollback()
                return None
            cursor.execute("""
                UPDATE o3central_tickets
                SET status='REVOGADO', revogado_at=COALESCE(revogado_at, NOW())
                WHERE gateway_id=%s AND status='ATIVO'
            """, (gateway_id,))
            gateway["tickets_revogados"] = cursor.rowcount
            cursor.execute("""
                UPDATE o3central_terminais
                SET status='REVOGADO', revogado_at=COALESCE(revogado_at, NOW()),
                    revogado_por=%s
                WHERE gateway_id=%s AND status<>'REVOGADO'
            """, (usuario_email, gateway_id))
            gateway["terminais_revogados"] = cursor.rowcount
            conn.commit()
            return gateway
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def inserir_gateway(cls, dados, redes):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO o3central_gateways (
                    uuid, cliente_id, ambiente_id, nome, endpoint_publico,
                    endereco_escuta, portal_url, status, ativo, created_by, updated_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDENTE', 1, %s, %s)
            """, (
                cls.generate_uuid(), dados["cliente_id"], dados.get("ambiente_id"), dados["nome"],
                dados["endpoint_publico"], dados["endereco_escuta"], dados.get("portal_url"),
                dados.get("usuario_email"), dados.get("usuario_email"),
            ))
            gateway_id = cursor.lastrowid
            for cidr in redes:
                cursor.execute(
                    "INSERT INTO o3central_gateway_redes (uuid, gateway_id, cidr) VALUES (%s, %s, %s)",
                    (cls.generate_uuid(), gateway_id, cidr),
                )
            conn.commit()
            return gateway_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def atualizar_conexao_gateway(cls, gateway_id, dados, usuario_email):
        """Atualiza os dados editáveis e a lista de redes sem alterar a identidade."""
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, status FROM o3central_gateways
                WHERE id=%s AND ativo=1 FOR UPDATE
            """, (gateway_id,))
            atual = cursor.fetchone()
            if not atual or atual["status"] == "REVOGADO":
                conn.rollback()
                return False
            cursor.execute("""
                UPDATE o3central_gateways
                SET nome=%s, ambiente_id=%s, endpoint_publico=%s,
                    endereco_escuta=%s, portal_url=%s,
                    policy_revision=policy_revision+1, updated_by=%s
                WHERE id=%s AND ativo=1 AND status<>'REVOGADO'
            """, (
                dados["nome"], dados.get("ambiente_id"), dados["endpoint_publico"],
                dados["endereco_escuta"], dados.get("portal_url"), usuario_email, gateway_id,
            ))
            redes = set(dados["redes"])
            cursor.execute(
                "SELECT id, cidr, ativo FROM o3central_gateway_redes WHERE gateway_id=%s FOR UPDATE",
                (gateway_id,),
            )
            redes_existentes = {row["cidr"]: row for row in cursor.fetchall()}
            for cidr, row in redes_existentes.items():
                ativo = 1 if cidr in redes else 0
                if int(row["ativo"]) != ativo:
                    cursor.execute(
                        "UPDATE o3central_gateway_redes SET ativo=%s WHERE id=%s",
                        (ativo, row["id"]),
                    )
            for cidr in redes - redes_existentes.keys():
                cursor.execute(
                    "INSERT INTO o3central_gateway_redes (uuid, gateway_id, cidr) VALUES (%s, %s, %s)",
                    (cls.generate_uuid(), gateway_id, cidr),
                )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def listar_clientes_ativos(cls):
        return cls.fetch_all("SELECT id, nome_fantasia, razao_social, cnpj FROM clientes WHERE ativo=1 ORDER BY nome_fantasia")

    @classmethod
    def listar_ambientes_cliente(cls, cliente_id):
        return cls.fetch_all("""
            SELECT DISTINCT a.id, a.nome, a.ambiente_tipo
            FROM ambientes a
            LEFT JOIN ambiente_clientes ac ON ac.ambiente_id = a.id
            WHERE a.ativo=1 AND (a.cliente_id=%s OR ac.cliente_id=%s)
            ORDER BY a.nome
        """, (cliente_id, cliente_id))

    @classmethod
    def listar_ambientes_gateway(cls):
        return cls.fetch_all("""
            SELECT a.id, a.nome, a.ambiente_tipo, a.cliente_id,
                   c.nome_fantasia AS cliente_nome, c.razao_social AS cliente_razao_social,
                   c.cnpj AS cliente_cnpj,
                   GROUP_CONCAT(DISTINCT ac.cliente_id ORDER BY ac.cliente_id) AS cliente_ids
            FROM ambientes a
            JOIN clientes c ON c.id = a.cliente_id
            LEFT JOIN ambiente_clientes ac ON ac.ambiente_id = a.id
            WHERE a.ativo = 1
            GROUP BY a.id, a.nome, a.ambiente_tipo, a.cliente_id, c.nome_fantasia,
                     c.razao_social, c.cnpj
            ORDER BY c.nome_fantasia, a.nome
        """)

    @classmethod
    def buscar_cliente_principal_ambiente(cls, ambiente_id):
        return cls.fetch_one("""
            SELECT a.id AS ambiente_id, a.cliente_id
            FROM ambientes a
            JOIN clientes c ON c.id = a.cliente_id AND c.ativo = 1
            WHERE a.id = %s AND a.ativo = 1
            LIMIT 1
        """, (ambiente_id,))

    @classmethod
    def ambiente_pertence_cliente(cls, ambiente_id, cliente_id):
        return bool(cls.fetch_one("""
            SELECT a.id FROM ambientes a
            LEFT JOIN ambiente_clientes ac ON ac.ambiente_id=a.id AND ac.cliente_id=%s
            WHERE a.id=%s AND a.ativo=1 AND (a.cliente_id=%s OR ac.cliente_id IS NOT NULL)
            LIMIT 1
        """, (cliente_id, ambiente_id, cliente_id)))

    @classmethod
    def listar_servicos(cls, gateway_id):
        return cls.fetch_all("""
            SELECT s.*, a.nome AS ambiente_nome, p.nome AS proxmox_nome,
                   p.vmid AS proxmox_vmid, p.node AS proxmox_node
            FROM o3central_servicos s
            LEFT JOIN ambientes a ON a.id = s.ambiente_id
            LEFT JOIN proxmox_vm_inventory p ON p.id = s.proxmox_inventory_id
            WHERE s.gateway_id = %s AND s.ativo = 1
            ORDER BY s.nome, s.porta_local
        """, (gateway_id,))

    @classmethod
    def buscar_servico(cls, servico_id):
        return cls.fetch_one("""
            SELECT s.*, g.nome AS gateway_nome, g.endpoint_publico,
                   c.nome_fantasia AS cliente_nome, a.nome AS ambiente_nome,
                   p.nome AS proxmox_nome, p.vmid AS proxmox_vmid,
                   p.node AS proxmox_node
            FROM o3central_servicos s
            JOIN o3central_gateways g ON g.id = s.gateway_id
            JOIN clientes c ON c.id = s.cliente_id
            LEFT JOIN ambientes a ON a.id = s.ambiente_id
            LEFT JOIN proxmox_vm_inventory p ON p.id = s.proxmox_inventory_id
            WHERE s.id = %s AND s.ativo = 1 AND g.ativo = 1
        """, (servico_id,))

    @classmethod
    def listar_recursos_proxmox(cls, ambiente_id, cliente_id):
        if not ambiente_id:
            return []
        return cls.fetch_all("""
            SELECT DISTINCT p.id, p.nome, p.vmid, p.node, p.tipo, p.status, p.ips
            FROM proxmox_vm_inventory p
            JOIN ambiente_proxmox_recursos apr ON apr.proxmox_inventory_id = p.id
            JOIN ambientes a ON a.id = apr.ambiente_id
            LEFT JOIN ambiente_clientes ac
                   ON ac.ambiente_id = a.id AND ac.cliente_id = %s
            WHERE apr.ambiente_id = %s AND p.ativo = 1 AND a.ativo = 1
              AND (a.cliente_id = %s OR ac.cliente_id IS NOT NULL)
            ORDER BY p.nome, p.vmid
        """, (cliente_id, ambiente_id, cliente_id))

    @classmethod
    def buscar_recurso_proxmox_vinculado(cls, proxmox_id, ambiente_id, cliente_id):
        return cls.fetch_one("""
            SELECT p.id, p.nome, p.vmid, p.node, p.tipo, p.status, p.ips
            FROM proxmox_vm_inventory p
            JOIN ambiente_proxmox_recursos apr ON apr.proxmox_inventory_id = p.id
            JOIN ambientes a ON a.id = apr.ambiente_id
            LEFT JOIN ambiente_clientes ac
                   ON ac.ambiente_id = a.id AND ac.cliente_id = %s
            WHERE p.id = %s AND apr.ambiente_id = %s
              AND p.ativo = 1 AND a.ativo = 1
              AND (a.cliente_id = %s OR ac.cliente_id IS NOT NULL)
            LIMIT 1
        """, (cliente_id, proxmox_id, ambiente_id, cliente_id))

    @classmethod
    def porta_local_em_uso(cls, gateway_id, porta_local, excluir_servico_id=None):
        sql = """
            SELECT id FROM o3central_servicos
            WHERE gateway_id = %s AND porta_local = %s AND ativo = 1
        """
        params = [gateway_id, porta_local]
        if excluir_servico_id:
            sql += " AND id <> %s"
            params.append(excluir_servico_id)
        sql += " LIMIT 1"
        return bool(cls.fetch_one(sql, tuple(params)))

    @classmethod
    def inserir_servico(cls, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO o3central_servicos (
                    uuid, gateway_id, cliente_id, ambiente_id, proxmox_inventory_id,
                    origem, nome, ip_destino, porta_destino, porta_local, protocolo,
                    tipo, snapshot_origem, ativo, created_by, updated_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)
            """, (
                cls.generate_uuid(), dados["gateway_id"], dados["cliente_id"],
                dados.get("ambiente_id"), dados.get("proxmox_inventory_id"), dados["origem"],
                dados["nome"], dados["ip_destino"], dados["porta_destino"], dados["porta_local"],
                dados["protocolo"], dados["tipo"], json.dumps(dados.get("snapshot_origem"), ensure_ascii=False)
                if dados.get("snapshot_origem") else None,
                dados.get("usuario_email"), dados.get("usuario_email"),
            ))
            servico_id = cursor.lastrowid
            cursor.execute("UPDATE o3central_gateways SET policy_revision=policy_revision+1 WHERE id=%s", (dados["gateway_id"],))
            conn.commit()
            return servico_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def atualizar_servico(cls, servico_id, dados, usuario_email):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE o3central_servicos
                SET ambiente_id=%s, proxmox_inventory_id=%s, origem=%s, nome=%s,
                    ip_destino=%s, porta_destino=%s, porta_local=%s, protocolo=%s,
                    tipo=%s, snapshot_origem=%s, updated_by=%s
                WHERE id=%s AND gateway_id=%s AND ativo=1
            """, (
                dados.get("ambiente_id"), dados.get("proxmox_inventory_id"),
                dados["origem"], dados["nome"], dados["ip_destino"],
                dados["porta_destino"], dados["porta_local"], dados["protocolo"],
                dados["tipo"], json.dumps(dados.get("snapshot_origem"), ensure_ascii=False)
                if dados.get("snapshot_origem") else None,
                usuario_email, servico_id, dados["gateway_id"],
            ))
            if cursor.rowcount == 0:
                cursor.execute("SELECT id FROM o3central_servicos WHERE id=%s AND gateway_id=%s AND ativo=1", (servico_id, dados["gateway_id"]))
                if not cursor.fetchone():
                    conn.rollback()
                    return False
            cursor.execute(
                "UPDATE o3central_gateways SET policy_revision=policy_revision+1 WHERE id=%s AND ativo=1",
                (dados["gateway_id"],),
            )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def listar_terminais(cls, cliente_id=None, status=None):
        filtros = []
        params = []
        if cliente_id:
            filtros.append("t.cliente_id = %s")
            params.append(cliente_id)
        if status:
            if status == "OFFLINE":
                filtros.append("(t.status = 'OFFLINE' OR (t.status = 'ATIVO' AND (t.last_seen_at IS NULL OR t.last_seen_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE))))")
            elif status == "ATIVO":
                filtros.append("t.status = 'ATIVO' AND t.last_seen_at >= DATE_SUB(NOW(), INTERVAL 3 MINUTE)")
            else:
                filtros.append("t.status = %s")
                params.append(status)
        where = "WHERE " + " AND ".join(filtros) if filtros else ""
        return cls.fetch_all(f"""
            SELECT t.*,
                   CASE WHEN t.revogado_at IS NOT NULL THEN 'REVOGADO'
                        WHEN t.status='ATIVO' AND (t.last_seen_at IS NULL OR t.last_seen_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE)) THEN 'OFFLINE'
                        ELSE t.status END AS status_exibido,
                   g.nome AS gateway_nome, c.nome_fantasia AS cliente_nome,
                   COUNT(ts.servico_id) AS servicos_total
            FROM o3central_terminais t
            JOIN o3central_gateways g ON g.id = t.gateway_id
            JOIN clientes c ON c.id = t.cliente_id
            LEFT JOIN o3central_terminal_servicos ts
                   ON ts.terminal_id = t.id AND ts.revogado_at IS NULL
            {where}
            GROUP BY t.id, g.nome, c.nome_fantasia
            ORDER BY c.nome_fantasia, t.hostname
        """, tuple(params))

    @classmethod
    def buscar_terminal(cls, terminal_id):
        terminal = cls.fetch_one("""
            SELECT t.*,
                   CASE WHEN t.revogado_at IS NOT NULL THEN 'REVOGADO'
                        WHEN t.status='ATIVO' AND (t.last_seen_at IS NULL OR t.last_seen_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE)) THEN 'OFFLINE'
                        ELSE t.status END AS status_exibido,
                   g.nome AS gateway_nome, g.endpoint_publico,
                   c.nome_fantasia AS cliente_nome
            FROM o3central_terminais t
            JOIN o3central_gateways g ON g.id = t.gateway_id
            JOIN clientes c ON c.id = t.cliente_id
            WHERE t.id = %s
        """, (terminal_id,))
        if terminal:
            terminal["servicos"] = cls.fetch_all("""
                SELECT s.id, s.nome, s.ip_destino, s.porta_destino,
                       s.porta_local, s.tipo, ts.posicao, ts.created_at
                FROM o3central_terminal_servicos ts
                JOIN o3central_servicos s ON s.id = ts.servico_id AND s.ativo = 1
                WHERE ts.terminal_id = %s AND ts.revogado_at IS NULL
                ORDER BY ts.posicao, s.nome
            """, (terminal_id,))
        return terminal

    @classmethod
    def revogar_terminal(cls, terminal_id, usuario_email):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, gateway_id, hostname, local_ip, status, revogado_at
                FROM o3central_terminais WHERE id=%s FOR UPDATE
            """, (terminal_id,))
            terminal = cursor.fetchone()
            if not terminal or terminal.get("revogado_at"):
                conn.rollback()
                return None
            cursor.execute("""
                UPDATE o3central_terminais
                SET status='REVOGADO', revogado_at=NOW(), revogado_por=%s, token_hash=NULL
                WHERE id=%s AND revogado_at IS NULL
            """, (usuario_email, terminal_id))
            cursor.execute("""
                UPDATE o3central_terminal_servicos
                SET revogado_at=COALESCE(revogado_at, NOW())
                WHERE terminal_id=%s AND revogado_at IS NULL
            """, (terminal_id,))
            cursor.execute("""
                UPDATE o3central_gateways SET policy_revision=policy_revision+1
                WHERE id=%s
            """, (terminal["gateway_id"],))
            conn.commit()
            terminal["status"] = "REVOGADO"
            return terminal
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def excluir_terminal_revogado(cls, terminal_id):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, hostname, local_ip, status, revogado_at
                FROM o3central_terminais WHERE id=%s FOR UPDATE
            """, (terminal_id,))
            terminal = cursor.fetchone()
            if not terminal or not terminal.get("revogado_at"):
                conn.rollback()
                return None
            cursor.execute("DELETE FROM o3central_terminais WHERE id=%s AND revogado_at IS NOT NULL", (terminal_id,))
            if cursor.rowcount != 1:
                conn.rollback()
                return None
            conn.commit()
            return terminal
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def listar_servicos_gateway(cls, gateway_id):
        return cls.fetch_all("""
            SELECT id, nome, ip_destino, porta_destino, porta_local, tipo
            FROM o3central_servicos
            WHERE gateway_id = %s AND ativo = 1
            ORDER BY nome, porta_local
        """, (gateway_id,))

    @classmethod
    def atualizar_concessoes_terminal(cls, terminal_id, servicos_ids, usuario_email):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, gateway_id, cliente_id, revogado_at
                FROM o3central_terminais WHERE id = %s FOR UPDATE
            """, (terminal_id,))
            terminal = cursor.fetchone()
            if not terminal:
                raise ValueError("Terminal não encontrado.")
            if terminal.get("revogado_at"):
                raise ValueError("Não é possível alterar concessões de um terminal revogado.")
            encontrados = []
            if servicos_ids:
                placeholders = ",".join(["%s"] * len(servicos_ids))
                cursor.execute(f"""
                    SELECT id FROM o3central_servicos
                    WHERE id IN ({placeholders}) AND gateway_id = %s
                      AND cliente_id = %s AND ativo = 1
                    FOR UPDATE
                """, tuple(servicos_ids) + (terminal["gateway_id"], terminal["cliente_id"]))
                encontrados = [linha["id"] for linha in cursor.fetchall()]
            if set(encontrados) != set(servicos_ids):
                raise ValueError("Um ou mais serviços não pertencem ao gateway e cliente do terminal.")
            cursor.execute("""
                UPDATE o3central_terminal_servicos
                SET revogado_at = NOW()
                WHERE terminal_id = %s AND revogado_at IS NULL
            """, (terminal_id,))
            for posicao, servico_id in enumerate(servicos_ids):
                cursor.execute("""
                    INSERT INTO o3central_terminal_servicos (
                        terminal_id, servico_id, gateway_id, cliente_id,
                        posicao, concedido_por, created_at, revogado_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, NOW(), NULL)
                    ON DUPLICATE KEY UPDATE
                        gateway_id=VALUES(gateway_id), cliente_id=VALUES(cliente_id),
                        posicao=VALUES(posicao), concedido_por=VALUES(concedido_por),
                        created_at=NOW(), revogado_at=NULL
                """, (
                    terminal_id, servico_id, terminal["gateway_id"], terminal["cliente_id"],
                    posicao, usuario_email,
                ))
            cursor.execute(
                "UPDATE o3central_gateways SET policy_revision=policy_revision+1 WHERE id=%s",
                (terminal["gateway_id"],),
            )
            conn.commit()
            return len(servicos_ids)
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def listar_tickets(cls, gateway_id=None, status=None):
        filtros = []
        params = []
        if gateway_id:
            filtros.append("t.gateway_id = %s")
            params.append(gateway_id)
        if status == "EXPIRADO":
            filtros.append("t.status = 'ATIVO' AND t.expires_at <= NOW()")
        elif status:
            filtros.append("t.status = %s")
            params.append(status)
        where = "WHERE " + " AND ".join(filtros) if filtros else ""
        return cls.fetch_all(f"""
            SELECT t.id, t.uuid, t.gateway_id, t.cliente_id, t.tipo, t.plataforma,
                   t.expires_at, t.max_instalacoes, t.total_instalacoes,
                   CASE WHEN t.status = 'ATIVO' AND t.expires_at <= NOW()
                        THEN 'EXPIRADO' ELSE t.status END AS status,
                   t.created_by, t.revogado_at, t.created_at,
                   g.nome AS gateway_nome, c.nome_fantasia AS cliente_nome,
                   COUNT(ts.servico_id) AS servicos_total
            FROM o3central_tickets t
            JOIN o3central_gateways g ON g.id = t.gateway_id
            JOIN clientes c ON c.id = t.cliente_id
            LEFT JOIN o3central_ticket_servicos ts ON ts.ticket_id = t.id
            {where}
            GROUP BY t.id, g.nome, c.nome_fantasia
            ORDER BY t.created_at DESC
        """, tuple(params))

    @classmethod
    def buscar_ticket(cls, ticket_id):
        ticket = cls.fetch_one("""
            SELECT t.id, t.uuid, t.gateway_id, t.cliente_id, t.tipo, t.plataforma,
                   t.expires_at, t.max_instalacoes, t.total_instalacoes,
                   CASE WHEN t.status = 'ATIVO' AND t.expires_at <= NOW()
                        THEN 'EXPIRADO' ELSE t.status END AS status,
                   t.created_by, t.revogado_at, t.created_at,
                   g.nome AS gateway_nome, c.nome_fantasia AS cliente_nome
            FROM o3central_tickets t
            JOIN o3central_gateways g ON g.id = t.gateway_id
            JOIN clientes c ON c.id = t.cliente_id
            WHERE t.id = %s
        """, (ticket_id,))
        if ticket:
            ticket["servicos"] = cls.fetch_all("""
                SELECT s.id, s.nome, s.tipo, s.ip_destino, s.porta_destino, s.porta_local
                FROM o3central_ticket_servicos ts
                JOIN o3central_servicos s ON s.id = ts.servico_id
                WHERE ts.ticket_id = %s
                ORDER BY ts.posicao, s.nome
            """, (ticket_id,))
        return ticket

    @classmethod
    def inserir_ticket(cls, dados, servicos_ids):
        return cls.inserir_tickets([dados], servicos_ids)[0]

    @classmethod
    def inserir_tickets(cls, tickets, servicos_ids):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            if not tickets:
                raise ValueError("Informe pelo menos um ticket para criar.")
            dados_gateway = tickets[0]
            cursor.execute("""
                SELECT id, cliente_id, status FROM o3central_gateways
                WHERE id = %s AND ativo = 1 FOR UPDATE
            """, (dados_gateway["gateway_id"],))
            gateway = cursor.fetchone()
            if not gateway:
                raise ValueError("Gateway não encontrado.")
            if gateway["status"] == "REVOGADO":
                raise ValueError("Não é possível criar tickets para um gateway revogado.")
            if any(dados["gateway_id"] != gateway["id"]
                   or dados["cliente_id"] != gateway["cliente_id"] for dados in tickets):
                raise ValueError("Os tickets precisam pertencer ao mesmo gateway e cliente.")
            encontrados = []
            if servicos_ids:
                placeholders = ",".join(["%s"] * len(servicos_ids))
                cursor.execute(f"""
                    SELECT id FROM o3central_servicos
                    WHERE id IN ({placeholders}) AND gateway_id = %s
                      AND cliente_id = %s AND ativo = 1 FOR UPDATE
                """, tuple(servicos_ids) + (gateway["id"], gateway["cliente_id"]))
                encontrados = [linha["id"] for linha in cursor.fetchall()]
            if set(encontrados) != set(servicos_ids):
                raise ValueError("Um ou mais serviços não pertencem ao gateway do ticket.")
            ticket_ids = []
            for dados in tickets:
                cursor.execute("""
                    INSERT INTO o3central_tickets (
                        uuid, gateway_id, cliente_id, token_hash, tipo, plataforma,
                        expires_at, max_instalacoes, total_instalacoes, status, created_by
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 0, 'ATIVO', %s)
                """, (
                    cls.generate_uuid(), gateway["id"], gateway["cliente_id"], dados["token_hash"],
                    dados["tipo"], dados.get("plataforma"), dados["expires_at"],
                    dados["max_instalacoes"], dados.get("usuario_email"),
                ))
                ticket_id = cursor.lastrowid
                ticket_ids.append(ticket_id)
                for posicao, servico_id in enumerate(servicos_ids):
                    cursor.execute("""
                        INSERT INTO o3central_ticket_servicos
                            (ticket_id, servico_id, gateway_id, posicao)
                        VALUES (%s, %s, %s, %s)
                    """, (ticket_id, servico_id, gateway["id"], posicao))
            conn.commit()
            return ticket_ids
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def revogar_ticket(cls, ticket_id):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE o3central_tickets
                SET status = 'REVOGADO', revogado_at = NOW()
                WHERE id = %s AND status = 'ATIVO' AND expires_at > NOW()
            """, (ticket_id,))
            alterados = cursor.rowcount
            conn.commit()
            return alterados == 1
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def excluir_ticket_removivel(cls, ticket_id):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, gateway_id, tipo, plataforma
                FROM o3central_tickets
                WHERE id=%s AND (
                    tipo='AGENT_LINK'
                    OR status IN ('REVOGADO', 'CONSUMIDO')
                    OR (status='ATIVO' AND expires_at<=NOW())
                )
                FOR UPDATE
            """, (ticket_id,))
            ticket = cursor.fetchone()
            if not ticket:
                conn.rollback()
                return None
            cursor.execute("DELETE FROM o3central_tickets WHERE id=%s", (ticket_id,))
            if cursor.rowcount != 1:
                conn.rollback()
                return None
            conn.commit()
            return ticket
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def excluir_gateway_revogado(cls, gateway_id):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, cliente_id, nome
                FROM o3central_gateways
                WHERE id=%s AND status='REVOGADO' AND ativo=1
                FOR UPDATE
            """, (gateway_id,))
            gateway = cursor.fetchone()
            if not gateway:
                conn.rollback()
                return None
            cursor.execute("SELECT COUNT(*) AS total FROM o3central_tickets WHERE gateway_id=%s", (gateway_id,))
            gateway["tickets"] = cursor.fetchone()["total"]
            cursor.execute("SELECT COUNT(*) AS total FROM o3central_terminais WHERE gateway_id=%s", (gateway_id,))
            gateway["terminais"] = cursor.fetchone()["total"]
            cursor.execute("SELECT COUNT(*) AS total FROM o3central_servicos WHERE gateway_id=%s", (gateway_id,))
            gateway["servicos"] = cursor.fetchone()["total"]

            # Remove associações antes dos objetos referenciados pelas FKs RESTRICT.
            cursor.execute("DELETE FROM o3central_ticket_servicos WHERE gateway_id=%s", (gateway_id,))
            cursor.execute("DELETE FROM o3central_tickets WHERE gateway_id=%s", (gateway_id,))
            cursor.execute("DELETE FROM o3central_terminal_servicos WHERE gateway_id=%s", (gateway_id,))
            cursor.execute("DELETE FROM o3central_terminais WHERE gateway_id=%s", (gateway_id,))
            cursor.execute("DELETE FROM o3central_servicos WHERE gateway_id=%s", (gateway_id,))
            cursor.execute("DELETE FROM o3central_gateways WHERE id=%s AND status='REVOGADO'", (gateway_id,))
            if cursor.rowcount != 1:
                conn.rollback()
                return None
            conn.commit()
            return gateway
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def registrar_rate_limit(cls, escopo, identidade_hash, janela_inicio, expires_at, limite):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT requisicoes FROM o3central_api_rate_limits
                WHERE escopo=%s AND identidade_hash=%s AND janela_inicio=%s
                FOR UPDATE
            """, (escopo, identidade_hash, janela_inicio))
            atual = cursor.fetchone()
            total = (atual["requisicoes"] if atual else 0) + 1
            if atual:
                cursor.execute("""
                    UPDATE o3central_api_rate_limits SET requisicoes=%s, expires_at=%s
                    WHERE escopo=%s AND identidade_hash=%s AND janela_inicio=%s
                """, (total, expires_at, escopo, identidade_hash, janela_inicio))
            else:
                cursor.execute("""
                    INSERT INTO o3central_api_rate_limits
                        (escopo, identidade_hash, janela_inicio, requisicoes, expires_at)
                    VALUES (%s, %s, %s, 1, %s)
                """, (escopo, identidade_hash, janela_inicio, expires_at))
            conn.commit()
            return total <= limite
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def reservar_idempotencia(cls, escopo, chave_hash, requisicao_hash, expires_at):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT requisicao_hash, status, resposta_criptografada, http_status
                FROM o3central_api_idempotencias
                WHERE escopo=%s AND chave_hash=%s FOR UPDATE
            """, (escopo, chave_hash))
            existente = cursor.fetchone()
            if existente:
                conn.commit()
                return {"novo": False, **existente}
            cursor.execute("""
                INSERT INTO o3central_api_idempotencias (
                    uuid, escopo, chave_hash, requisicao_hash, status, expires_at
                ) VALUES (%s, %s, %s, %s, 'PROCESSANDO', %s)
            """, (cls.generate_uuid(), escopo, chave_hash, requisicao_hash, expires_at))
            conn.commit()
            return {"novo": True, "requisicao_hash": requisicao_hash, "status": "PROCESSANDO"}
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def concluir_idempotencia(cls, escopo, chave_hash, resposta_criptografada, http_status):
        return cls.execute("""
            UPDATE o3central_api_idempotencias
            SET status='CONCLUIDO', resposta_criptografada=%s, http_status=%s
            WHERE escopo=%s AND chave_hash=%s AND status='PROCESSANDO'
        """, (resposta_criptografada, http_status, escopo, chave_hash))

    @classmethod
    def falhar_idempotencia(cls, escopo, chave_hash):
        return cls.execute("""
            DELETE FROM o3central_api_idempotencias
            WHERE escopo=%s AND chave_hash=%s AND status='PROCESSANDO'
        """, (escopo, chave_hash))

    @classmethod
    def consumir_ticket_gateway(cls, token_hash, identidade, idempotencia=None):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            ticket = cls._ticket_enrollment(cursor, token_hash, {
                "GATEWAY", "GATEWAY_UPDATE", "GATEWAY_REINSTALL"
            })
            cursor.execute("""
                SELECT id, uuid, cliente_id, status FROM o3central_gateways
                WHERE id=%s AND ativo=1 FOR UPDATE
            """, (ticket["gateway_id"],))
            gateway = cursor.fetchone()
            if (not gateway or gateway["cliente_id"] != ticket["cliente_id"]
                    or gateway["status"] == "REVOGADO"):
                raise ValueError("TICKET_INVALIDO")
            cursor.execute("""
                UPDATE o3central_gateways SET gateway_token_hash=%s, host_public_key=%s,
                    public_key_fingerprint=%s,
                    certificate_pem=%s, certificate_fingerprint=%s,
                    certificate_serial=%s, certificate_expires_at=%s,
                    status='PENDENTE', versao=%s, last_seen_at=NULL, updated_by='enrollment'
                WHERE id=%s
            """, (
                identidade["token_hash"], identidade["public_key"], identidade["public_key_fingerprint"], identidade["certificate_pem"],
                identidade["certificate_fingerprint"], identidade["certificate_serial"],
                identidade["certificate_expires_at"], identidade.get("agent_version"), gateway["id"],
            ))
            cls._contabilizar_ticket(cursor, ticket)
            cls._concluir_idempotencia_cursor(cursor, idempotencia)
            conn.commit()
            return {**gateway, "ticket_tipo": ticket["tipo"]}
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def buscar_contexto_ticket_token(cls, token_hash):
        contexto = cls.fetch_one("""
            SELECT t.id AS ticket_id, t.tipo, t.plataforma, g.uuid AS gateway_uuid,
                   g.endpoint_publico, g.endereco_escuta, g.host_public_key,
                   g.status AS gateway_status
            FROM o3central_tickets t
            JOIN o3central_gateways g ON g.id=t.gateway_id AND g.ativo=1
            WHERE t.token_hash=%s AND t.status='ATIVO' AND t.expires_at>NOW()
              AND t.total_instalacoes<t.max_instalacoes AND g.status<>'REVOGADO'
            LIMIT 1
        """, (token_hash,))
        if contexto and contexto["tipo"] == "AGENT_LINK":
            contexto["servicos"] = cls.fetch_all("""
                SELECT s.id, s.uuid, s.nome, s.ip_destino, s.porta_destino,
                       s.porta_local, s.protocolo, s.tipo
                FROM o3central_ticket_servicos ts
                JOIN o3central_servicos s ON s.id=ts.servico_id AND s.ativo=1
                WHERE ts.ticket_id=%s ORDER BY ts.posicao
            """, (contexto["ticket_id"],))
        return contexto

    @classmethod
    def consumir_ticket_agente(cls, token_hash, identidade, idempotencia=None):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            ticket = cls._ticket_enrollment(cursor, token_hash, {"AGENT_LINK"})
            if identidade.get("plataforma") != ticket.get("plataforma"):
                raise ValueError("PLATAFORMA_INVALIDA")
            cursor.execute("""
                SELECT id, uuid, cliente_id, endpoint_publico, host_public_key, status
                FROM o3central_gateways WHERE id=%s AND ativo=1 FOR UPDATE
            """, (ticket["gateway_id"],))
            gateway = cursor.fetchone()
            if (not gateway or gateway["cliente_id"] != ticket["cliente_id"]
                    or gateway["status"] != "ATIVO" or not gateway.get("host_public_key")):
                raise ValueError("GATEWAY_INDISPONIVEL")
            cursor.execute("SELECT id FROM o3central_terminais WHERE public_key_fingerprint=%s LIMIT 1 FOR UPDATE", (identidade["public_key_fingerprint"],))
            if cursor.fetchone():
                raise ValueError("IDENTIDADE_JA_CADASTRADA")
            cursor.execute("""
                INSERT INTO o3central_terminais (
                    uuid, gateway_id, cliente_id, hostname, local_ip, os, agent_version,
                    public_key, public_key_fingerprint, certificate_pem, certificate_fingerprint, certificate_serial,
                    certificate_expires_at, token_hash, status, last_seen_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'CADASTRADO', NULL)
            """, (
                identidade["uuid"], gateway["id"], gateway["cliente_id"], identidade["hostname"],
                identidade.get("local_ip"), identidade.get("os"), identidade.get("agent_version"),
                identidade["public_key"], identidade["public_key_fingerprint"], identidade["certificate_pem"],
                identidade["certificate_fingerprint"], identidade["certificate_serial"],
                identidade["certificate_expires_at"], identidade["token_hash"],
            ))
            terminal_id = cursor.lastrowid
            cursor.execute("""
                SELECT s.id, s.uuid, s.nome, s.ip_destino, s.porta_destino,
                       s.porta_local, s.protocolo, s.tipo
                FROM o3central_ticket_servicos ts
                JOIN o3central_servicos s ON s.id=ts.servico_id
                WHERE ts.ticket_id=%s AND ts.gateway_id=%s AND s.gateway_id=%s
                  AND s.cliente_id=%s AND s.ativo=1 ORDER BY ts.posicao
                FOR UPDATE
            """, (ticket["id"], gateway["id"], gateway["id"], gateway["cliente_id"]))
            servicos = cursor.fetchall()
            if not servicos:
                raise ValueError("TICKET_SEM_SERVICOS")
            if {item["id"] for item in servicos} != set(identidade.get("servicos_esperados") or []):
                raise ValueError("POLITICA_ALTERADA")
            for posicao, servico in enumerate(servicos):
                cursor.execute("""
                    INSERT INTO o3central_terminal_servicos
                        (terminal_id, servico_id, gateway_id, cliente_id, posicao, concedido_por)
                    VALUES (%s, %s, %s, %s, %s, 'enrollment')
                """, (terminal_id, servico["id"], gateway["id"], gateway["cliente_id"], posicao))
            cls._contabilizar_ticket(cursor, ticket)
            cls._concluir_idempotencia_cursor(cursor, idempotencia)
            conn.commit()
            return {"id": terminal_id, "uuid": identidade["uuid"], "gateway": gateway, "servicos": servicos}
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @staticmethod
    def _ticket_enrollment(cursor, token_hash, tipos):
        placeholders = ",".join(["%s"] * len(tipos))
        cursor.execute(f"""
            SELECT id, gateway_id, cliente_id, token_hash, tipo, plataforma,
                   max_instalacoes, total_instalacoes
            FROM o3central_tickets
            WHERE token_hash=%s AND status='ATIVO' AND expires_at>NOW()
              AND total_instalacoes<max_instalacoes AND tipo IN ({placeholders})
            FOR UPDATE
        """, (token_hash, *sorted(tipos)))
        ticket = cursor.fetchone()
        if not ticket or not hmac.compare_digest(ticket["token_hash"], token_hash):
            raise ValueError("TICKET_INVALIDO")
        return ticket

    @staticmethod
    def _contabilizar_ticket(cursor, ticket):
        novo_total = ticket["total_instalacoes"] + 1
        status = "CONSUMIDO" if novo_total >= ticket["max_instalacoes"] else "ATIVO"
        cursor.execute("""
            UPDATE o3central_tickets SET total_instalacoes=%s, status=%s
            WHERE id=%s
        """, (novo_total, status, ticket["id"]))

    @staticmethod
    def _concluir_idempotencia_cursor(cursor, idempotencia):
        if not idempotencia:
            return
        cursor.execute("""
            UPDATE o3central_api_idempotencias
            SET status='CONCLUIDO', resposta_criptografada=%s, http_status=%s
            WHERE escopo=%s AND chave_hash=%s AND status='PROCESSANDO'
        """, (
            idempotencia["resposta_criptografada"], idempotencia["http_status"],
            idempotencia["escopo"], idempotencia["chave_hash"],
        ))
        if cursor.rowcount != 1:
            raise ValueError("IDEMPOTENCIA_INDISPONIVEL")

    @classmethod
    def autenticar_gateway(cls, token_hash):
        gateway = cls.fetch_one("""
            SELECT id, uuid, cliente_id, gateway_token_hash, status, policy_revision,
                   endpoint_publico, host_public_key, certificate_expires_at
            FROM o3central_gateways
            WHERE gateway_token_hash=%s AND ativo=1 AND status IN ('PENDENTE', 'ATIVO', 'OFFLINE')
              AND certificate_expires_at>NOW() LIMIT 1
        """, (token_hash,))
        if not gateway or not hmac.compare_digest(gateway.get("gateway_token_hash") or "", token_hash):
            return None
        gateway.pop("gateway_token_hash", None)
        return gateway

    @classmethod
    def sincronizar_gateway(cls, gateway_id, resumo):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, uuid, cliente_id, status, policy_revision
                FROM o3central_gateways WHERE id=%s AND ativo=1 FOR UPDATE
            """, (gateway_id,))
            gateway = cursor.fetchone()
            if not gateway or gateway["status"] == "REVOGADO":
                raise ValueError("IDENTIDADE_REVOGADA")
            cursor.execute("""
                UPDATE o3central_gateways SET last_seen_at=NOW(), status='ATIVO', versao=%s
                WHERE id=%s
            """, (resumo.get("agent_version"), gateway_id))
            cursor.execute("""
                INSERT INTO o3central_gateway_reports (
                    gateway_id, received_at, versao, terminais_total,
                    sessoes_total, payload_json
                ) VALUES (%s, NOW(), %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE received_at=NOW(), versao=VALUES(versao),
                    terminais_total=VALUES(terminais_total), sessoes_total=VALUES(sessoes_total),
                    payload_json=VALUES(payload_json)
            """, (
                gateway_id, resumo.get("agent_version"), resumo.get("terminals_total", 0),
                resumo.get("sessions_total", 0), json.dumps(resumo, ensure_ascii=False),
            ))
            cursor.execute("""
                SELECT uuid AS id, cidr FROM o3central_gateway_redes
                WHERE gateway_id=%s AND ativo=1 ORDER BY cidr
            """, (gateway_id,))
            redes = cursor.fetchall()
            cursor.execute("""
                SELECT uuid AS id, nome AS name, ip_destino AS destination_ip,
                       porta_destino AS destination_port, porta_local AS local_port,
                       protocolo AS protocol, tipo AS type
                FROM o3central_servicos WHERE gateway_id=%s AND ativo=1 ORDER BY id
            """, (gateway_id,))
            servicos = cursor.fetchall()
            cursor.execute("""
                SELECT t.uuid AS id, t.certificate_fingerprint, t.certificate_serial,
                       t.certificate_expires_at
                FROM o3central_terminais t
                WHERE t.gateway_id=%s AND t.status='ATIVO' AND t.revogado_at IS NULL
                  AND t.certificate_expires_at>NOW()
                ORDER BY t.id
            """, (gateway_id,))
            terminais = cursor.fetchall()
            cursor.execute("""
                SELECT t.uuid AS terminal_id, s.uuid AS service_id
                FROM o3central_terminal_servicos ts
                JOIN o3central_terminais t ON t.id=ts.terminal_id
                JOIN o3central_servicos s ON s.id=ts.servico_id AND s.ativo=1
                WHERE t.gateway_id=%s AND t.status='ATIVO' AND t.revogado_at IS NULL
                  AND t.certificate_expires_at>NOW() AND ts.revogado_at IS NULL
                  AND ts.gateway_id=%s AND s.gateway_id=%s
                ORDER BY t.id, ts.posicao, s.id
            """, (gateway_id, gateway_id, gateway_id))
            concessoes = cursor.fetchall()
            servicos_por_terminal = {}
            for concessao in concessoes:
                servicos_por_terminal.setdefault(concessao["terminal_id"], []).append(concessao["service_id"])
            for terminal in terminais:
                terminal["services"] = servicos_por_terminal.get(terminal["id"], [])
            conn.commit()
            return {"gateway": gateway, "networks": redes, "services": servicos,
                    "terminals": terminais}
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def autenticar_terminal(cls, token_hash):
        terminal = cls.fetch_one("""
            SELECT t.id, t.uuid, t.gateway_id, t.cliente_id, t.token_hash,
                   t.status, t.revogado_at, g.policy_revision
            FROM o3central_terminais t
            JOIN o3central_gateways g ON g.id=t.gateway_id AND g.ativo=1
            WHERE t.token_hash=%s AND t.status IN ('CADASTRADO', 'ATIVO', 'OFFLINE')
              AND t.certificate_expires_at>NOW() AND g.status<>'REVOGADO' LIMIT 1
        """, (token_hash,))
        if (not terminal or terminal.get("revogado_at")
                or not hmac.compare_digest(terminal.get("token_hash") or "", token_hash)):
            return None
        terminal.pop("token_hash", None)
        return terminal

    @classmethod
    def politica_terminal(cls, terminal_id, agent_version=None, local_ip=None):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT t.id, t.uuid, t.gateway_id, t.status, t.revogado_at,
                       g.uuid AS gateway_uuid, g.endpoint_publico, g.host_public_key,
                       g.policy_revision, g.status AS gateway_status
                FROM o3central_terminais t
                JOIN o3central_gateways g ON g.id=t.gateway_id AND g.ativo=1
                WHERE t.id=%s FOR UPDATE
            """, (terminal_id,))
            terminal = cursor.fetchone()
            if (not terminal or terminal.get("revogado_at")
                    or terminal["status"] == "REVOGADO"
                    or terminal.get("gateway_status") == "REVOGADO"):
                raise ValueError("IDENTIDADE_REVOGADA")
            cursor.execute("""
                UPDATE o3central_terminais SET last_seen_at=NOW(), status='ATIVO',
                    agent_version=COALESCE(%s, agent_version),
                    local_ip=COALESCE(%s, local_ip) WHERE id=%s
            """, (agent_version, local_ip, terminal_id))
            cursor.execute("""
                SELECT s.uuid AS id, s.nome AS name, s.ip_destino AS destination_ip,
                       s.porta_destino AS destination_port, s.porta_local AS local_port,
                       s.protocolo AS protocol, s.tipo AS type
                FROM o3central_terminal_servicos ts
                JOIN o3central_servicos s ON s.id=ts.servico_id AND s.ativo=1
                WHERE ts.terminal_id=%s AND ts.revogado_at IS NULL
                  AND s.gateway_id=%s ORDER BY ts.posicao, s.id
            """, (terminal_id, terminal["gateway_id"]))
            servicos = cursor.fetchall()
            conn.commit()
            return {"terminal": terminal, "services": servicos}
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def processar_jobs_operacionais(cls):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE o3central_gateways SET status='OFFLINE'
                WHERE ativo=1 AND status='ATIVO'
                  AND last_seen_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE)
            """)
            gateways = cursor.rowcount
            cursor.execute("""
                UPDATE o3central_terminais SET status='OFFLINE'
                WHERE revogado_at IS NULL AND status='ATIVO'
                  AND last_seen_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE)
            """)
            terminais = cursor.rowcount
            cursor.execute("""
                UPDATE o3central_tickets SET status='EXPIRADO'
                WHERE status='ATIVO' AND expires_at <= NOW()
            """)
            tickets = cursor.rowcount
            cursor.execute("DELETE FROM o3central_api_idempotencias WHERE expires_at <= NOW()")
            idempotencias = cursor.rowcount
            cursor.execute("DELETE FROM o3central_api_rate_limits WHERE expires_at <= NOW()")
            rate_limits = cursor.rowcount
            conn.commit()
            return {
                "gateways_offline": gateways, "terminais_offline": terminais,
                "tickets_expirados": tickets, "idempotencias_removidas": idempotencias,
                "rate_limits_removidos": rate_limits,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)
