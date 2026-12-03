from datetime import datetime

from app.repositories.base_repository import BaseRepository


class O3CentralWindowsBuildRepository(BaseRepository):
    @classmethod
    def criar_job(cls, ticket_id, uuid, versao, payload_criptografado, usuario_email):
        return cls.execute_insert("""
            INSERT INTO o3central_windows_build_jobs
                (uuid, ticket_id, versao, payload_criptografado, created_by)
            VALUES (%s, %s, %s, %s, %s)
        """, (uuid, ticket_id, versao, payload_criptografado, usuario_email))

    @classmethod
    def reivindicar_job(cls, worker_id, lease_seconds=1200):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                UPDATE o3central_windows_build_jobs j
                JOIN o3central_tickets t ON t.id=j.ticket_id
                JOIN o3central_gateways g ON g.id=t.gateway_id
                SET j.status='CANCELADO', j.payload_criptografado=NULL,
                    j.completed_at=NOW(), j.erro_codigo='TICKET_INDISPONIVEL',
                    j.lease_ate=NULL
                WHERE j.status IN ('PENDENTE', 'EM_BUILD')
                  AND (t.status<>'ATIVO' OR t.expires_at<=NOW()
                       OR t.total_instalacoes>=t.max_instalacoes OR g.status='REVOGADO')
            """)
            cursor.execute("""
                UPDATE o3central_windows_build_jobs
                SET status='FALHA', payload_criptografado=NULL,
                    completed_at=NOW(), erro_codigo='TENTATIVAS_EXCEDIDAS'
                WHERE status='EM_BUILD' AND lease_ate < NOW() AND tentativas >= 3
            """)
            cursor.execute("""
                SELECT j.id, j.uuid, j.ticket_id, j.versao, j.payload_criptografado,
                       t.uuid AS ticket_uuid, t.status AS ticket_status,
                       t.expires_at, t.total_instalacoes, t.max_instalacoes,
                       g.status AS gateway_status
                FROM o3central_windows_build_jobs j
                JOIN o3central_tickets t ON t.id = j.ticket_id
                JOIN o3central_gateways g ON g.id = t.gateway_id
                WHERE j.tentativas < 3 AND (j.status = 'PENDENTE'
                   OR (j.status = 'EM_BUILD' AND j.lease_ate < NOW()))
                ORDER BY j.id
                LIMIT 1 FOR UPDATE
            """)
            job = cursor.fetchone()
            if not job:
                conn.commit()
                return None
            if (job["ticket_status"] != "ATIVO" or job["gateway_status"] == "REVOGADO"
                    or job["expires_at"] <= datetime.now()
                    or job["total_instalacoes"] >= job["max_instalacoes"]):
                cursor.execute("""
                    UPDATE o3central_windows_build_jobs
                    SET status='CANCELADO', payload_criptografado=NULL,
                        completed_at=NOW(), erro_codigo='TICKET_INDISPONIVEL'
                    WHERE id=%s
                """, (job["id"],))
                conn.commit()
                return None
            cursor.execute("""
                UPDATE o3central_windows_build_jobs
                SET status='EM_BUILD', worker_id=%s,
                    lease_ate=DATE_ADD(NOW(), INTERVAL %s SECOND),
                    tentativas=tentativas+1, started_at=COALESCE(started_at, NOW())
                WHERE id=%s
            """, (worker_id, lease_seconds, job["id"]))
            conn.commit()
            return job
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def concluir_job(cls, job_id, worker_id, nome, sha256, tamanho, caminho):
        return cls.execute_delete_count("""
            UPDATE o3central_windows_build_jobs
            SET status='PRONTO', payload_criptografado=NULL,
                arquivo_nome=%s, arquivo_sha256=%s, arquivo_tamanho=%s,
                caminho_artefato=%s, lease_ate=NULL, erro_codigo=NULL,
                completed_at=NOW()
            WHERE id=%s AND worker_id=%s AND status='EM_BUILD'
        """, (nome, sha256, tamanho, caminho, job_id, worker_id)) == 1

    @classmethod
    def falhar_job(cls, job_id, worker_id, codigo, retry=False):
        status = "PENDENTE" if retry else "FALHA"
        return cls.execute_delete_count("""
            UPDATE o3central_windows_build_jobs
            SET status=%s, worker_id=NULL, lease_ate=NULL,
                erro_codigo=%s,
                payload_criptografado=CASE WHEN %s THEN payload_criptografado ELSE NULL END,
                completed_at=CASE WHEN %s THEN NULL ELSE NOW() END
            WHERE id=%s AND worker_id=%s AND status='EM_BUILD'
        """, (status, codigo[:80], retry, retry, job_id, worker_id)) == 1

    @classmethod
    def buscar_por_ticket(cls, ticket_id):
        return cls.fetch_one("""
            SELECT j.id, j.uuid, j.ticket_id, j.versao, j.status, j.arquivo_nome,
                   j.arquivo_sha256, j.arquivo_tamanho, j.caminho_artefato,
                   j.erro_codigo, j.tentativas, j.created_at, j.completed_at,
                   t.status AS ticket_status, t.expires_at, t.total_instalacoes,
                   t.max_instalacoes
            FROM o3central_windows_build_jobs j
            JOIN o3central_tickets t ON t.id=j.ticket_id
            WHERE j.ticket_id=%s
        """, (ticket_id,))

    @classmethod
    def limpar_instaladores_invalidos(cls):
        conn = cls.connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT j.id, j.caminho_artefato
                FROM o3central_windows_build_jobs j
                JOIN o3central_tickets t ON t.id=j.ticket_id
                JOIN o3central_gateways g ON g.id=t.gateway_id
                WHERE j.status='PRONTO'
                  AND (t.status<>'ATIVO' OR t.expires_at<=NOW()
                       OR t.total_instalacoes>=t.max_instalacoes OR g.status='REVOGADO')
                FOR UPDATE
            """)
            jobs = cursor.fetchall()
            if jobs:
                ids = [job["id"] for job in jobs]
                placeholders = ",".join(["%s"] * len(ids))
                cursor.execute(f"""
                    UPDATE o3central_windows_build_jobs
                    SET status='CANCELADO', caminho_artefato=NULL,
                        payload_criptografado=NULL, lease_ate=NULL,
                        erro_codigo='TICKET_INDISPONIVEL'
                    WHERE id IN ({placeholders})
                """, tuple(ids))
            conn.commit()
            return [job["caminho_artefato"] for job in jobs if job.get("caminho_artefato")]
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def buscar_job_worker(cls, job_id, worker_id):
        return cls.fetch_one("""
            SELECT j.id, j.uuid, j.ticket_id, j.versao, j.status, j.tentativas,
                   t.status AS ticket_status,
                   t.expires_at, g.status AS gateway_status
            FROM o3central_windows_build_jobs j
            JOIN o3central_tickets t ON t.id=j.ticket_id
            JOIN o3central_gateways g ON g.id=t.gateway_id
            WHERE j.id=%s AND j.worker_id=%s
        """, (job_id, worker_id))
