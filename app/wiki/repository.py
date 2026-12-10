from app.repositories.base_repository import BaseRepository
import hashlib
import json


class WikiRepository(BaseRepository):
    @classmethod
    def buscar_artigo_publicado(cls, artigo_id):
        return cls.fetch_one(
            """SELECT a.*, v.id AS version_id, v.numero AS versao, v.titulo, v.resumo, v.conteudo_html,
                      v.conteudo_texto, v.data_vigencia, v.data_revisao, v.processo_objetivo, v.processo_escopo,
                      v.processo_pre_requisitos, v.processo_entradas, v.processo_etapas, v.processo_responsaveis,
                      v.processo_saidas, v.processo_excecoes, v.processo_escalonamento, v.processo_referencias,
                      d.nome AS departamento, d.gestor_user_id, gestor.nome AS gestor_nome,
                      gestor.email AS gestor_email,
                      c.nome AS categoria
               FROM wiki_articles a JOIN wiki_article_versions v ON v.id=a.published_version_id
               LEFT JOIN wiki_departments d ON d.id=a.department_id
               LEFT JOIN auth_usuarios gestor ON gestor.id=d.gestor_user_id
               LEFT JOIN wiki_categories c ON c.id=a.category_id
               WHERE a.id=%s AND a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED'""",
            (artigo_id,),
        )

    @classmethod
    def versoes_artigo(cls, artigo_id):
        return cls.fetch_all(
            "SELECT id,numero,titulo,resumo,status,autor_user_id,revisor_user_id,motivo_decisao,data_vigencia,data_revisao,created_at,updated_at FROM wiki_article_versions WHERE article_id=%s ORDER BY numero DESC",
            (artigo_id,),
        )

    @classmethod
    def criar_artigo(cls, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """INSERT INTO wiki_articles (uuid,codigo,slug,department_id,category_id,tipo,classificacao,owner_user_id,created_by)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (cls.generate_uuid(), dados["codigo"], dados["slug"], dados.get("department_id"),
                 dados.get("category_id"), dados["tipo"], dados["classificacao"], dados.get("owner_user_id"), dados.get("actor")),
            )
            artigo_id = cursor.lastrowid
            cursor.execute(
                """INSERT INTO wiki_article_versions
                   (uuid,article_id,numero,titulo,resumo,conteudo_html,conteudo_texto,processo_objetivo,processo_escopo,
                    processo_pre_requisitos,processo_entradas,processo_etapas,processo_responsaveis,processo_saidas,
                    processo_excecoes,processo_escalonamento,processo_referencias,status,autor_user_id,hash_conteudo,data_revisao)
                   VALUES (%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'DRAFT',%s,%s,%s)""",
                (cls.generate_uuid(), artigo_id, dados["titulo"], dados.get("resumo"), dados["conteudo_html"],
                 dados.get("conteudo_texto"), *(dados.get(campo) for campo in (
                     "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
                     "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
                     "processo_escalonamento", "processo_referencias")),
                 dados.get("autor_user_id"), dados["hash_conteudo"], dados.get("data_revisao")),
            )
            conn.commit()
            return artigo_id, cursor.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def buscar_versao(cls, version_id):
        return cls.fetch_one(
            "SELECT v.*, a.codigo, a.tipo, a.department_id, a.category_id, a.classificacao, a.archived_at FROM wiki_article_versions v JOIN wiki_articles a ON a.id=v.article_id WHERE v.id=%s",
            (version_id,),
        )

    @classmethod
    def salvar_versao(cls, version_id, dados, hash_atual):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """UPDATE wiki_article_versions SET titulo=%s,resumo=%s,conteudo_html=%s,conteudo_texto=%s,
                   processo_objetivo=%s,processo_escopo=%s,processo_pre_requisitos=%s,processo_entradas=%s,
                   processo_etapas=%s,processo_responsaveis=%s,processo_saidas=%s,processo_excecoes=%s,
                   processo_escalonamento=%s,processo_referencias=%s,hash_conteudo=%s,data_revisao=%s
                   WHERE id=%s AND status='DRAFT' AND hash_conteudo <=> %s""",
                (dados["titulo"], dados.get("resumo"), dados["conteudo_html"], dados.get("conteudo_texto"),
                 *(dados.get(campo) for campo in (
                     "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
                     "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
                     "processo_escalonamento", "processo_referencias")),
                 dados["hash_conteudo"], dados.get("data_revisao"), version_id, hash_atual),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("A versão mudou ou não está mais em rascunho. Recarregue o artigo antes de editar.")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def nova_versao(cls, artigo_id, dados):
        return cls.execute_insert(
            """INSERT INTO wiki_article_versions
               (uuid,article_id,numero,titulo,resumo,conteudo_html,conteudo_texto,processo_objetivo,processo_escopo,
                processo_pre_requisitos,processo_entradas,processo_etapas,processo_responsaveis,processo_saidas,
                processo_excecoes,processo_escalonamento,processo_referencias,status,autor_user_id,hash_conteudo,data_revisao)
               SELECT %s,a.id,(SELECT COALESCE(MAX(numero),0)+1 FROM wiki_article_versions WHERE article_id=a.id),
                      %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'DRAFT',%s,%s,%s
               FROM wiki_articles a JOIN wiki_article_versions vigente ON vigente.id=a.published_version_id
               WHERE a.id=%s AND a.archived_at IS NULL""",
            (cls.generate_uuid(), dados["titulo"], dados.get("resumo"), dados["conteudo_html"], dados.get("conteudo_texto"),
             *(dados.get(campo) for campo in (
                 "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
                 "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
                 "processo_escalonamento", "processo_referencias")),
             dados.get("autor_user_id"), dados["hash_conteudo"], dados.get("data_revisao"), artigo_id),
        )

    @classmethod
    def transicionar_versao(cls, version_id, estados_atuais, estado_novo, actor_id, motivo=None):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            placeholders = ",".join(["%s"] * len(estados_atuais))
            if estado_novo in ("APPROVED", "CHANGES_REQUESTED"):
                cursor.execute(
                    f"UPDATE wiki_article_versions SET status=%s,revisor_user_id=%s,motivo_decisao=%s WHERE id=%s AND status IN ({placeholders})",
                    (estado_novo, actor_id, motivo, version_id, *estados_atuais),
                )
            else:
                cursor.execute(
                    f"UPDATE wiki_article_versions SET status=%s WHERE id=%s AND status IN ({placeholders})",
                    (estado_novo, version_id, *estados_atuais),
                )
            changed = cursor.rowcount == 1
            conn.commit()
            return changed
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def registrar_aprovacao(cls, version_id, reviewer_id, decisao, motivo=None):
        return cls.execute_insert(
            "INSERT INTO wiki_article_approvals (version_id,reviewer_user_id,decisao,motivo) VALUES (%s,%s,%s,%s)",
            (version_id, reviewer_id, decisao, motivo),
        )

    @classmethod
    def publicar_versao(cls, version_id):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT article_id FROM wiki_article_versions WHERE id=%s AND status='APPROVED' FOR UPDATE", (version_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError("Somente uma versão aprovada pode ser publicada.")
            artigo_id = row[0]
            cursor.execute("UPDATE wiki_article_versions SET status='SUPERSEDED' WHERE article_id=%s AND status='PUBLISHED'", (artigo_id,))
            cursor.execute("UPDATE wiki_article_versions SET status='PUBLISHED' WHERE id=%s AND status='APPROVED'", (version_id,))
            if cursor.rowcount != 1:
                raise RuntimeError("A versão não está mais aprovada.")
            cursor.execute("UPDATE wiki_articles SET published_version_id=%s WHERE id=%s AND archived_at IS NULL", (version_id, artigo_id))
            conn.commit()
            return artigo_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def arquivar_artigo(cls, artigo_id):
        return cls.execute("UPDATE wiki_articles SET archived_at=NOW() WHERE id=%s AND archived_at IS NULL", (artigo_id,))

    @classmethod
    def favoritar(cls, user_id, article_id):
        return cls.execute("INSERT IGNORE INTO wiki_favorites (user_id,article_id) VALUES (%s,%s)", (user_id, article_id))

    @classmethod
    def remover_favorito(cls, user_id, article_id):
        return cls.execute("DELETE FROM wiki_favorites WHERE user_id=%s AND article_id=%s", (user_id, article_id))

    @classmethod
    def usuario_favoritou(cls, user_id, article_id):
        return bool(cls.scalar("SELECT 1 FROM wiki_favorites WHERE user_id=%s AND article_id=%s", (user_id, article_id)))

    @classmethod
    def favoritos_usuario(cls, user_id):
        return cls.fetch_all(
            """SELECT a.id,a.codigo,v.titulo,v.resumo,d.nome AS departamento,v.numero AS versao
               FROM wiki_favorites f JOIN wiki_articles a ON a.id=f.article_id
               JOIN wiki_article_versions v ON v.id=a.published_version_id
               LEFT JOIN wiki_departments d ON d.id=a.department_id
               WHERE f.user_id=%s AND a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED'
               ORDER BY f.created_at DESC""", (user_id,)
        )

    @classmethod
    def criar_atividade_raci(cls, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO wiki_responsibility_activities (uuid,activity,descricao,article_id,status,created_by) VALUES (%s,%s,%s,%s,'IN_REVIEW',%s)",
                (cls.generate_uuid(), dados["activity"], dados.get("descricao"), dados.get("article_id"), dados.get("created_by")),
            )
            activity_id = cursor.lastrowid
            for role in ("R", "A", "C", "I"):
                for department_id in dados.get("roles", {}).get(role, []):
                    cursor.execute("INSERT INTO wiki_responsibility_roles (activity_id,department_id,role) VALUES (%s,%s,%s)", (activity_id, department_id, role))
            conn.commit()
            return activity_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def atualizar_atividade_raci(cls, activity_id, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """UPDATE wiki_responsibility_activities
                   SET activity=%s,descricao=%s,article_id=%s,status='IN_REVIEW',version=version+1,
                       approved_by=NULL,approved_at=NULL
                   WHERE id=%s AND status<>'ARCHIVED'""",
                (dados["activity"], dados.get("descricao"), dados.get("article_id"), activity_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Atividade RACI não encontrada ou arquivada.")
            cursor.execute("DELETE FROM wiki_responsibility_roles WHERE activity_id=%s", (activity_id,))
            for role in ("R", "A", "C", "I"):
                for department_id in dados.get("roles", {}).get(role, []):
                    cursor.execute(
                        "INSERT INTO wiki_responsibility_roles (activity_id,department_id,role) VALUES (%s,%s,%s)",
                        (activity_id, department_id, role),
                    )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def buscar_responsabilidade(cls, activity_id):
        atividade = cls.fetch_one(
            "SELECT * FROM wiki_responsibility_activities WHERE id=%s AND status<>'ARCHIVED'",
            (activity_id,),
        )
        if atividade:
            atividade["roles"] = cls.fetch_all(
                "SELECT department_id,role FROM wiki_responsibility_roles WHERE activity_id=%s",
                (activity_id,),
            )
        return atividade

    @classmethod
    def detalhe_responsabilidade(cls, activity_id):
        atividade = cls.fetch_one(
            """SELECT a.*,u.nome AS aprovador_nome,art.codigo AS artigo_codigo,v.titulo AS artigo_titulo
               FROM wiki_responsibility_activities a
               LEFT JOIN auth_usuarios u ON u.id=a.approved_by
               LEFT JOIN wiki_articles art ON art.id=a.article_id
               LEFT JOIN wiki_article_versions v ON v.id=art.published_version_id
               WHERE a.id=%s AND a.status<>'ARCHIVED'""",
            (activity_id,),
        )
        if atividade:
            atividade["roles"] = cls.fetch_all(
                """SELECT r.role,d.id AS department_id,d.nome AS department_name
                   FROM wiki_responsibility_roles r JOIN wiki_departments d ON d.id=r.department_id
                   WHERE r.activity_id=%s ORDER BY FIELD(r.role,'R','A','C','I'),d.ordem,d.nome""",
                (activity_id,),
            )
        return atividade

    @classmethod
    def responsabilidades(cls):
        atividades = cls.fetch_all(
            """SELECT a.*,u.nome AS aprovador_nome FROM wiki_responsibility_activities a
               LEFT JOIN auth_usuarios u ON u.id=a.approved_by WHERE a.status<>'ARCHIVED'
               ORDER BY a.updated_at DESC,a.activity"""
        )
        for atividade in atividades:
            atividade["roles"] = cls.fetch_all(
                "SELECT r.role,d.id AS department_id,d.nome AS department_name FROM wiki_responsibility_roles r JOIN wiki_departments d ON d.id=r.department_id WHERE r.activity_id=%s ORDER BY d.ordem,d.nome",
                (atividade["id"],),
            )
        return atividades

    @classmethod
    def publicar_raci(cls, activity_id, actor_id):
        return cls.execute_delete_count(
            "UPDATE wiki_responsibility_activities SET status='PUBLISHED',approved_by=%s,approved_at=NOW() WHERE id=%s AND status='IN_REVIEW'",
            (actor_id, activity_id),
        )

    @classmethod
    def arquivar_raci(cls, activity_id):
        return cls.execute_delete_count(
            "UPDATE wiki_responsibility_activities SET status='ARCHIVED' WHERE id=%s AND status<>'ARCHIVED'",
            (activity_id,),
        )

    @classmethod
    def registrar_visualizacao(cls, artigo_id, user_id):
        return cls.execute("INSERT INTO wiki_article_views (article_id,user_id) VALUES (%s,%s)", (artigo_id, user_id))

    @classmethod
    def lista_artigos_gestao(cls):
        return cls.fetch_all(
            """SELECT a.id AS article_id,a.codigo,a.archived_at,v.id AS version_id,v.numero,v.titulo,v.status,v.updated_at,d.nome AS departamento
               FROM wiki_articles a JOIN wiki_article_versions v ON v.article_id=a.id
               LEFT JOIN wiki_departments d ON d.id=a.department_id
               WHERE a.archived_at IS NULL AND v.id=(SELECT v2.id FROM wiki_article_versions v2 WHERE v2.article_id=a.id ORDER BY v2.numero DESC LIMIT 1)
               ORDER BY v.updated_at DESC LIMIT 300"""
        )

    @classmethod
    def tamanho_anexos(cls):
        return int(cls.scalar("SELECT COALESCE(SUM(tamanho),0) FROM wiki_article_attachments") or 0)

    @classmethod
    def inserir_anexo(cls, dados):
        return cls.execute_insert(
            """INSERT INTO wiki_article_attachments
               (uuid,version_id,storage_key,nome_original,mime_type,tamanho,sha256,created_by)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (cls.generate_uuid(), dados["version_id"], dados["storage_key"], dados["nome_original"],
             dados["mime_type"], dados["tamanho"], dados["sha256"], dados.get("created_by")),
        )

    @classmethod
    def anexos_versao(cls, version_id):
        return cls.fetch_all("SELECT id,nome_original,mime_type,tamanho,created_at FROM wiki_article_attachments WHERE version_id=%s ORDER BY nome_original", (version_id,))

    @classmethod
    def leitura_usuario(cls, version_id, user_id):
        return cls.fetch_one("SELECT * FROM wiki_article_acknowledgments WHERE version_id=%s AND user_id=%s", (version_id, user_id))

    @classmethod
    def atribuir_leituras(cls, version_id, due_at=None, department_id=None):
        where = "u.status='ATIVO' AND u.acesso_wiki=1"
        params = [version_id, due_at]
        join = ""
        if department_id:
            join = "JOIN wiki_department_members m ON m.user_id=u.id AND m.department_id=%s AND m.ativo=1"
            params.append(department_id)
        return cls.execute(
            f"""INSERT IGNORE INTO wiki_article_acknowledgments (version_id,user_id,due_at)
                SELECT %s,u.id,%s FROM auth_usuarios u {join} WHERE {where}""", params
        )

    @classmethod
    def confirmar_leitura(cls, version_id, user_id):
        return cls.execute_delete_count(
            "UPDATE wiki_article_acknowledgments SET status='ACKNOWLEDGED',acknowledged_at=NOW() WHERE version_id=%s AND user_id=%s AND status='PENDING'",
            (version_id, user_id),
        )

    @classmethod
    def leituras_pendentes_usuario(cls, user_id):
        return cls.fetch_all(
            """SELECT ack.id,ack.version_id,ack.due_at,ack.assigned_at,a.id AS article_id,a.codigo,v.titulo,v.numero
               FROM wiki_article_acknowledgments ack JOIN wiki_article_versions v ON v.id=ack.version_id
               JOIN wiki_articles a ON a.id=v.article_id
               WHERE ack.user_id=%s AND ack.status='PENDING' AND a.published_version_id=v.id
                 AND a.archived_at IS NULL AND a.classificacao='INTERNO' ORDER BY ack.due_at,v.titulo""", (user_id,)
        )

    @classmethod
    def departamentos_geridos_usuario(cls, user_id):
        return cls.fetch_all(
            """SELECT id,nome FROM wiki_departments
               WHERE ativo=1 AND (gestor_user_id=%s OR substituto_user_id=%s)
               ORDER BY ordem,nome""",
            (user_id, user_id),
        )

    @classmethod
    def resumo_leituras_obrigatorias(cls, department_ids=None):
        filtros = [
            "a.archived_at IS NULL", "a.classificacao='INTERNO'", "a.published_version_id=v.id",
            "v.status='PUBLISHED'", "ack.status IN ('PENDING','ACKNOWLEDGED')",
        ]
        params = []
        joins = ""
        if department_ids is not None:
            ids = [int(item) for item in department_ids if str(item).isdigit()]
            if not ids:
                return []
            placeholders = ",".join(["%s"] * len(ids))
            filtros.append(f"a.department_id IN ({placeholders})")
            params.extend(ids)
            joins = "JOIN wiki_department_members membro ON membro.department_id=a.department_id AND membro.user_id=ack.user_id AND membro.ativo=1"
        return cls.fetch_all(
            f"""SELECT v.id AS version_id,v.numero,a.id AS article_id,a.codigo,v.titulo,
                       d.nome AS departamento,COUNT(*) AS total_pessoas,
                       SUM(ack.status='ACKNOWLEDGED') AS confirmadas,
                       SUM(ack.status='PENDING') AS pendentes,
                       SUM(ack.status='PENDING' AND ack.due_at < CURDATE()) AS atrasadas,
                       MIN(ack.due_at) AS primeiro_prazo,MAX(ack.due_at) AS ultimo_prazo
                FROM wiki_article_acknowledgments ack
                JOIN wiki_article_versions v ON v.id=ack.version_id
                JOIN wiki_articles a ON a.id=v.article_id
                LEFT JOIN wiki_departments d ON d.id=a.department_id
                {joins}
                WHERE {' AND '.join(filtros)}
                GROUP BY v.id,v.numero,a.id,a.codigo,v.titulo,d.nome
                ORDER BY MAX(ack.assigned_at) DESC,v.titulo""",
            tuple(params),
        )

    @classmethod
    def detalhe_leituras_obrigatorias(cls, version_id, department_ids=None):
        filtros = [
            "v.id=%s", "a.archived_at IS NULL", "a.classificacao='INTERNO'",
            "a.published_version_id=v.id", "v.status='PUBLISHED'",
            "ack.status IN ('PENDING','ACKNOWLEDGED')",
        ]
        params = [version_id]
        joins = ""
        if department_ids is not None:
            ids = [int(item) for item in department_ids if str(item).isdigit()]
            if not ids:
                return []
            placeholders = ",".join(["%s"] * len(ids))
            filtros.append(f"a.department_id IN ({placeholders})")
            params.extend(ids)
            joins = "JOIN wiki_department_members membro ON membro.department_id=a.department_id AND membro.user_id=ack.user_id AND membro.ativo=1"
        return cls.fetch_all(
            f"""SELECT ack.status,ack.assigned_at,ack.due_at,ack.acknowledged_at,
                       CASE WHEN ack.status='ACKNOWLEDGED' THEN 'ACKNOWLEDGED'
                            WHEN ack.due_at IS NOT NULL AND ack.due_at < CURDATE() THEN 'OVERDUE'
                            ELSE 'PENDING' END AS situacao,
                       u.nome AS usuario_nome,u.email AS usuario_email,a.id AS article_id,
                       a.codigo,v.titulo,v.numero,d.nome AS departamento
                FROM wiki_article_acknowledgments ack
                JOIN wiki_article_versions v ON v.id=ack.version_id
                JOIN wiki_articles a ON a.id=v.article_id
                JOIN auth_usuarios u ON u.id=ack.user_id
                LEFT JOIN wiki_departments d ON d.id=a.department_id
                {joins}
                WHERE {' AND '.join(filtros)}
                ORDER BY CASE ack.status WHEN 'PENDING' THEN 0 ELSE 1 END,ack.due_at,u.nome""",
            tuple(params),
        )

    @classmethod
    def invalidar_leituras_usuario(cls, user_id):
        return cls.execute(
            "UPDATE wiki_article_acknowledgments SET status='REVOKED' WHERE user_id=%s AND status='PENDING'", (user_id,)
        )

    @classmethod
    def versao_publicada(cls, version_id):
        return cls.fetch_one(
            "SELECT v.id,v.article_id,a.published_version_id,a.archived_at,v.status FROM wiki_article_versions v JOIN wiki_articles a ON a.id=v.article_id WHERE v.id=%s",
            (version_id,),
        )

    @classmethod
    def criar_sugestao(cls, article_id, user_id, suggestion):
        return cls.execute_insert(
            "INSERT INTO wiki_change_requests (uuid,article_id,user_id,suggestion) VALUES (%s,%s,%s,%s)",
            (cls.generate_uuid(), article_id, user_id, suggestion),
        )

    @classmethod
    def listar_sugestoes(cls):
        return cls.fetch_all(
            """SELECT c.*,u.nome AS usuario_nome,a.codigo,v.titulo AS artigo_titulo
               FROM wiki_change_requests c JOIN auth_usuarios u ON u.id=c.user_id
               JOIN wiki_articles a ON a.id=c.article_id
               LEFT JOIN wiki_article_versions v ON v.id=a.published_version_id
               WHERE c.status IN ('OPEN','IN_PROGRESS') ORDER BY c.created_at"""
        )

    @classmethod
    def atualizar_sugestao(cls, suggestion_id, status, assigned_to, resolution):
        return cls.execute_delete_count(
            "UPDATE wiki_change_requests SET status=%s,assigned_to=%s,resolution=%s WHERE id=%s AND status IN ('OPEN','IN_PROGRESS')",
            (status, assigned_to, resolution, suggestion_id),
        )

    @classmethod
    def buscar_departamento(cls, department_id):
        return cls.fetch_one("SELECT * FROM wiki_departments WHERE id=%s", (department_id,))

    @classmethod
    def departamento_nome_existe(cls, nome, ignorar_id=None):
        sql = "SELECT id FROM wiki_departments WHERE TRIM(nome)=TRIM(%s)"
        params = [nome]
        if ignorar_id is not None:
            sql += " AND id<>%s"
            params.append(ignorar_id)
        sql += " LIMIT 1"
        return cls.fetch_one(sql, tuple(params)) is not None

    @classmethod
    def membros_departamento(cls, department_id):
        return cls.fetch_all("SELECT user_id FROM wiki_department_members WHERE department_id=%s AND ativo=1", (department_id,))

    @classmethod
    def membros_departamento_detalhe(cls, department_id):
        return cls.fetch_all(
            """SELECT u.id,u.nome,u.email,m.papel
               FROM wiki_department_members m JOIN auth_usuarios u ON u.id=m.user_id
               WHERE m.department_id=%s AND m.ativo=1 AND u.status='ATIVO'
               ORDER BY u.nome""",
            (department_id,),
        )

    @classmethod
    def atualizar_departamento(cls, department_id, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """UPDATE wiki_departments SET nome=%s,slug=%s,descricao=%s,objetivo=%s,gestor_user_id=%s,
                   substituto_user_id=%s,canais=%s,ferramentas=%s,indicadores=%s,ordem=%s,ativo=%s,updated_by=%s
                   WHERE id=%s""",
                (dados["nome"], dados["slug"], dados.get("descricao"), dados.get("objetivo"),
                 dados.get("gestor_user_id"), dados.get("substituto_user_id"), dados.get("canais"),
                 dados.get("ferramentas"), dados.get("indicadores"), dados.get("ordem", 0),
                 dados.get("ativo", 1), dados.get("actor"), department_id),
            )
            if cursor.rowcount < 0:
                raise RuntimeError("Não foi possível atualizar o departamento.")
            cursor.execute("UPDATE wiki_department_members SET ativo=0 WHERE department_id=%s", (department_id,))
            for user_id in dados.get("membros", []):
                cursor.execute(
                    "INSERT INTO wiki_department_members (department_id,user_id,papel,ativo) VALUES (%s,%s,'MEMBRO',1) "
                    "ON DUPLICATE KEY UPDATE ativo=1",
                    (department_id, user_id),
                )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def departamento_tem_vinculos(cls, department_id):
        row = cls.fetch_one(
            """SELECT
                 (SELECT COUNT(*) FROM wiki_articles WHERE department_id=%s) AS artigos,
                 (SELECT COUNT(*) FROM wiki_responsibility_roles WHERE department_id=%s) AS papeis_raci,
                 (SELECT COUNT(*) FROM wiki_learning_paths WHERE department_id=%s) AS trilhas""",
            (department_id, department_id, department_id),
        ) or {}
        return any(int(row.get(chave) or 0) for chave in ("artigos", "papeis_raci", "trilhas"))

    @classmethod
    def excluir_departamento(cls, department_id):
        return cls.execute_delete_count("DELETE FROM wiki_departments WHERE id=%s", (department_id,))

    @classmethod
    def artigo_por_versao(cls, version_id):
        return cls.fetch_one(
            "SELECT v.*,a.id AS article_id,a.codigo,a.archived_at FROM wiki_article_versions v "
            "JOIN wiki_articles a ON a.id=v.article_id WHERE v.id=%s", (version_id,)
        )

    @classmethod
    def restaurar_versao_como_rascunho(cls, version_id, actor_id):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""SELECT article_id,titulo,resumo,conteudo_html,conteudo_texto,data_revisao,
                              processo_objetivo,processo_escopo,processo_pre_requisitos,processo_entradas,processo_etapas,
                              processo_responsaveis,processo_saidas,processo_excecoes,processo_escalonamento,processo_referencias
                              FROM wiki_article_versions WHERE id=%s""", (version_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError("Versão histórica não encontrada.")
            (article_id, titulo, resumo, conteudo_html, conteudo_texto, data_revisao, *process_fields) = row
            hash_payload = {"html": conteudo_html or "", **dict(zip((
                "processo_objetivo", "processo_escopo", "processo_pre_requisitos", "processo_entradas",
                "processo_etapas", "processo_responsaveis", "processo_saidas", "processo_excecoes",
                "processo_escalonamento", "processo_referencias"), process_fields))}
            digest = hashlib.sha256(json.dumps(hash_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            cursor.execute(
                """INSERT INTO wiki_article_versions (uuid,article_id,numero,titulo,resumo,conteudo_html,conteudo_texto,
                   processo_objetivo,processo_escopo,processo_pre_requisitos,processo_entradas,processo_etapas,
                   processo_responsaveis,processo_saidas,processo_excecoes,processo_escalonamento,processo_referencias,
                   status,autor_user_id,hash_conteudo,data_revisao)
                   SELECT %s,a.id,(SELECT COALESCE(MAX(numero),0)+1 FROM wiki_article_versions WHERE article_id=a.id),
                   %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'DRAFT',%s,%s,%s
                   FROM wiki_articles a WHERE a.id=%s AND a.archived_at IS NULL""",
                (cls.generate_uuid(), titulo, resumo, conteudo_html, conteudo_texto, *process_fields,
                 actor_id, digest, data_revisao, article_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("O artigo foi arquivado e não aceita novos rascunhos.")
            version_new = cursor.lastrowid
            conn.commit()
            return article_id, version_new
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def artigos_publicados_trilha(cls):
        return cls.fetch_all(
            """SELECT a.id AS article_id,a.codigo,v.id AS version_id,v.titulo
               FROM wiki_articles a JOIN wiki_article_versions v ON v.id=a.published_version_id
               WHERE a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED' ORDER BY v.titulo"""
        )

    @classmethod
    def criar_trilha(cls, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO wiki_learning_paths (uuid,nome,descricao,department_id,funcao,created_by) VALUES (%s,%s,%s,%s,%s,%s)",
                (cls.generate_uuid(), dados["nome"], dados.get("descricao"), dados.get("department_id"), dados.get("funcao"), dados.get("created_by")),
            )
            path_id = cursor.lastrowid
            for ordem, version_id in enumerate(dados["version_ids"], start=1):
                cursor.execute("INSERT INTO wiki_learning_path_steps (path_id,version_id,ordem,obrigatorio) VALUES (%s,%s,%s,1)", (path_id, version_id, ordem))
            conn.commit()
            return path_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def trilhas_usuario(cls, user_id):
        return cls.fetch_all(
            """SELECT p.*,d.nome AS departamento,
                      COUNT(a.id) AS total_etapas,
                      SUM(CASE WHEN a.id IS NOT NULL AND pr.status='COMPLETED' THEN 1 ELSE 0 END) AS etapas_concluidas
               FROM wiki_learning_paths p LEFT JOIN wiki_departments d ON d.id=p.department_id
               LEFT JOIN wiki_learning_path_steps s ON s.path_id=p.id
               LEFT JOIN wiki_article_versions v ON v.id=s.version_id
               LEFT JOIN wiki_articles a ON a.id=v.article_id AND a.published_version_id=v.id AND a.archived_at IS NULL AND a.classificacao='INTERNO'
               LEFT JOIN wiki_learning_progress pr ON pr.step_id=s.id AND pr.user_id=%s
               WHERE p.ativo=1 AND (p.department_id IS NULL OR EXISTS
                   (SELECT 1 FROM wiki_department_members m WHERE m.department_id=p.department_id AND m.user_id=%s AND m.ativo=1))
               GROUP BY p.id ORDER BY p.nome""", (user_id, user_id)
        )

    @classmethod
    def trilha_usuario(cls, path_id, user_id):
        return cls.fetch_one(
            """SELECT p.id,p.nome,p.descricao FROM wiki_learning_paths p WHERE p.id=%s AND p.ativo=1
               AND (p.department_id IS NULL OR EXISTS (SELECT 1 FROM wiki_department_members m
                    WHERE m.department_id=p.department_id AND m.user_id=%s AND m.ativo=1))""", (path_id, user_id)
        )

    @classmethod
    def passos_trilha_usuario(cls, path_id, user_id):
        return cls.fetch_all(
            """SELECT s.id AS step_id,s.ordem,s.obrigatorio,v.id AS version_id,v.titulo,a.id AS article_id,a.codigo,
                      pr.status,pr.completed_at,a.published_version_id
               FROM wiki_learning_paths p JOIN wiki_learning_path_steps s ON s.path_id=p.id
               JOIN wiki_article_versions v ON v.id=s.version_id JOIN wiki_articles a ON a.id=v.article_id
               LEFT JOIN wiki_learning_progress pr ON pr.step_id=s.id AND pr.user_id=%s
               WHERE p.id=%s AND p.ativo=1 AND (p.department_id IS NULL OR EXISTS
                   (SELECT 1 FROM wiki_department_members m WHERE m.department_id=p.department_id AND m.user_id=%s AND m.ativo=1))
                 AND a.archived_at IS NULL AND a.classificacao='INTERNO' AND a.published_version_id=v.id
               ORDER BY s.ordem""", (user_id, path_id, user_id)
        )

    @classmethod
    def concluir_etapa_trilha(cls, step_id, user_id):
        return cls.execute_delete_count(
            """INSERT INTO wiki_learning_progress (user_id,step_id,status,completed_at)
               SELECT %s,s.id,'COMPLETED',NOW() FROM wiki_learning_path_steps s JOIN wiki_learning_paths p ON p.id=s.path_id
               JOIN wiki_article_versions v ON v.id=s.version_id JOIN wiki_articles a ON a.id=v.article_id
               WHERE s.id=%s AND p.ativo=1 AND (p.department_id IS NULL OR EXISTS
                   (SELECT 1 FROM wiki_department_members m WHERE m.department_id=p.department_id AND m.user_id=%s AND m.ativo=1))
                 AND a.published_version_id=v.id AND a.archived_at IS NULL AND a.classificacao='INTERNO'
               ON DUPLICATE KEY UPDATE status='COMPLETED',completed_at=NOW()""", (user_id, step_id, user_id)
        )

    @classmethod
    def anexo_publicado(cls, attachment_id):
        return cls.fetch_one(
            """SELECT f.*,v.article_id,a.published_version_id,a.classificacao,a.archived_at,v.status
               FROM wiki_article_attachments f JOIN wiki_article_versions v ON v.id=f.version_id
               JOIN wiki_articles a ON a.id=v.article_id
               WHERE f.id=%s AND v.id=a.published_version_id AND v.status='PUBLISHED'
                 AND a.classificacao='INTERNO' AND a.archived_at IS NULL""", (attachment_id,)
        )

    @classmethod
    def registrar_auditoria_wiki(cls, actor_id, action, entity_type, entity_id=None, version_id=None, metadata=None):
        import json
        return cls.execute_insert(
            "INSERT INTO wiki_audit_logs (actor_user_id,action,entity_type,entity_id,version_id,metadata) VALUES (%s,%s,%s,%s,%s,%s)",
            (actor_id, action, entity_type, entity_id, version_id, json.dumps(metadata or {}, ensure_ascii=False)),
        )

    @classmethod
    def listar_rascunhos(cls, user_id=None):
        where = "" if user_id is None else "AND v.autor_user_id=%s"
        params = () if user_id is None else (user_id,)
        return cls.fetch_all(
            f"""SELECT a.id AS article_id,a.codigo,a.archived_at,v.id AS version_id,v.numero,v.titulo,v.status,v.updated_at
                FROM wiki_article_versions v JOIN wiki_articles a ON a.id=v.article_id
                WHERE v.status IN ('DRAFT','IN_REVIEW','CHANGES_REQUESTED','APPROVED') AND a.archived_at IS NULL {where}
                ORDER BY v.updated_at DESC LIMIT 200""", params
        )

    @classmethod
    def departamentos(cls, incluir_inativos=False):
        where = "" if incluir_inativos else "WHERE d.ativo=1"
        return cls.fetch_all(
            f"""
            SELECT d.*, gestor.nome AS gestor_nome, substituto.nome AS substituto_nome,
                   (SELECT COUNT(*) FROM wiki_department_members m WHERE m.department_id=d.id AND m.ativo=1) AS total_membros,
                   (SELECT COUNT(*) FROM wiki_articles a WHERE a.department_id=d.id AND a.archived_at IS NULL) AS total_artigos
            FROM wiki_departments d
            LEFT JOIN auth_usuarios gestor ON gestor.id=d.gestor_user_id
            LEFT JOIN auth_usuarios substituto ON substituto.id=d.substituto_user_id
            {where}
            ORDER BY d.ordem, d.nome
            """
        )

    @classmethod
    def usuarios_ativos(cls):
        return cls.fetch_all("SELECT id,nome,email FROM auth_usuarios WHERE status='ATIVO' ORDER BY nome")

    @classmethod
    def categorias(cls):
        return cls.fetch_all(
            "SELECT c.*, p.nome AS categoria_pai FROM wiki_categories c "
            "LEFT JOIN wiki_categories p ON p.id=c.parent_id "
            "WHERE c.ativo=1 ORDER BY c.ordem, c.nome"
        )

    @classmethod
    def artigos_publicados(cls, busca=None, limite=12):
        where = ["a.archived_at IS NULL", "v.status='PUBLISHED'", "a.classificacao='INTERNO'"]
        params = []
        if busca:
            import re
            termos = re.findall(r"[\wÀ-ÿ]+", busca, flags=re.UNICODE)[:12]
            if termos:
                where.append("MATCH(v.titulo,v.resumo,v.conteudo_texto) AGAINST (%s IN BOOLEAN MODE)")
                params.append(" ".join(f"+{termo}*" for termo in termos))
            else:
                where.append("1=0")
        params.append(max(1, min(int(limite or 12), 50)))
        return cls.fetch_all(
            """
            SELECT a.id, a.codigo, a.slug, a.tipo, d.nome AS departamento,
                   v.id AS version_id, v.numero AS versao, v.titulo, v.resumo, v.updated_at
            FROM wiki_articles a
            JOIN wiki_article_versions v ON v.id=a.published_version_id
            LEFT JOIN wiki_departments d ON d.id=a.department_id
            WHERE """ + " AND ".join(where) + " ORDER BY v.updated_at DESC LIMIT %s",
            params,
        )

    @classmethod
    def dashboard_resumo(cls):
        return cls.fetch_one(
            """SELECT
                 (SELECT COUNT(*) FROM wiki_articles a JOIN wiki_article_versions v ON v.id=a.published_version_id
                   WHERE a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED') AS publicados,
                 (SELECT COUNT(*) FROM wiki_articles a JOIN wiki_article_versions v ON v.article_id=a.id
                   WHERE a.archived_at IS NULL AND v.id=(SELECT MAX(v2.id) FROM wiki_article_versions v2 WHERE v2.article_id=a.id)
                     AND v.status IN ('DRAFT','CHANGES_REQUESTED')) AS rascunhos,
                 (SELECT COUNT(*) FROM wiki_articles a JOIN wiki_article_versions v ON v.article_id=a.id
                   WHERE a.archived_at IS NULL AND v.id=(SELECT MAX(v2.id) FROM wiki_article_versions v2 WHERE v2.article_id=a.id)
                     AND v.status='IN_REVIEW') AS em_revisao,
                 (SELECT COUNT(*) FROM wiki_articles a JOIN wiki_article_versions v ON v.id=a.published_version_id
                   WHERE a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED'
                     AND v.data_revisao IS NOT NULL AND v.data_revisao<CURDATE()) AS revisoes_atrasadas"""
        ) or {"publicados": 0, "rascunhos": 0, "em_revisao": 0, "revisoes_atrasadas": 0}

    @classmethod
    def artigos_mais_acessados(cls, limite=5):
        return cls.fetch_all(
            """SELECT a.id,a.codigo,v.titulo,COUNT(view.id) AS visualizacoes
               FROM wiki_article_views view JOIN wiki_articles a ON a.id=view.article_id
               JOIN wiki_article_versions v ON v.id=a.published_version_id
               WHERE a.archived_at IS NULL AND a.classificacao='INTERNO' AND v.status='PUBLISHED'
                 AND view.viewed_at>=DATE_SUB(NOW(),INTERVAL 30 DAY)
               GROUP BY a.id,a.codigo,v.titulo ORDER BY visualizacoes DESC,v.titulo LIMIT %s""",
            (max(1, min(int(limite or 5), 10)),),
        )

    @classmethod
    def criar_departamento(cls, dados):
        conn = cls.connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """INSERT INTO wiki_departments
                (uuid,nome,slug,descricao,objetivo,gestor_user_id,substituto_user_id,canais,ferramentas,indicadores,ordem,created_by,updated_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (cls.generate_uuid(), dados["nome"], dados["slug"], dados.get("descricao"), dados.get("objetivo"),
                 dados.get("gestor_user_id"), dados.get("substituto_user_id"), dados.get("canais"),
                 dados.get("ferramentas"), dados.get("indicadores"), dados.get("ordem", 0),
                 dados.get("actor"), dados.get("actor")),
            )
            department_id = cursor.lastrowid
            for user_id in dados.get("membros", []):
                cursor.execute("INSERT IGNORE INTO wiki_department_members (department_id,user_id) VALUES (%s,%s)", (department_id, user_id))
            conn.commit()
            return department_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cls.close(conn, cursor)

    @classmethod
    def criar_categoria(cls, nome, slug, descricao=None, actor=None):
        return cls.execute_insert(
            "INSERT INTO wiki_categories (uuid,nome,slug,descricao) VALUES (%s,%s,%s,%s)",
            (cls.generate_uuid(), nome, slug, descricao),
        )

    @classmethod
    def buscar_categoria(cls, category_id):
        return cls.fetch_one("SELECT * FROM wiki_categories WHERE id=%s", (category_id,))

    @classmethod
    def atualizar_categoria(cls, category_id, nome, slug, descricao):
        return cls.execute(
            "UPDATE wiki_categories SET nome=%s,slug=%s,descricao=%s WHERE id=%s AND ativo=1",
            (nome, slug, descricao, category_id),
        )

    @classmethod
    def categoria_tem_vinculos(cls, category_id):
        row = cls.fetch_one(
            """SELECT
                 (SELECT COUNT(*) FROM wiki_articles WHERE category_id=%s) AS artigos,
                 (SELECT COUNT(*) FROM wiki_categories WHERE parent_id=%s) AS subcategorias""",
            (category_id, category_id),
        ) or {}
        return any(int(row.get(chave) or 0) for chave in ("artigos", "subcategorias"))

    @classmethod
    def excluir_categoria(cls, category_id):
        return cls.execute_delete_count("DELETE FROM wiki_categories WHERE id=%s AND ativo=1", (category_id,))
