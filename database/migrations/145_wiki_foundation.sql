ALTER TABLE auth_usuarios
    ADD COLUMN acesso_wiki TINYINT(1) NOT NULL DEFAULT 0 AFTER possui_agenda;

CREATE TABLE IF NOT EXISTS wiki_departments (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    nome VARCHAR(120) NOT NULL,
    slug VARCHAR(140) NOT NULL UNIQUE,
    descricao TEXT NULL,
    objetivo TEXT NULL,
    gestor_user_id BIGINT NULL,
    substituto_user_id BIGINT NULL,
    canais TEXT NULL,
    ferramentas TEXT NULL,
    indicadores TEXT NULL,
    ordem INT NOT NULL DEFAULT 0,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_by VARCHAR(255) NULL,
    updated_by VARCHAR(255) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_wiki_departments_ativo_ordem (ativo, ordem),
    CONSTRAINT fk_wiki_department_manager FOREIGN KEY (gestor_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_department_substitute FOREIGN KEY (substituto_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_department_members (
    department_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT NOT NULL,
    papel VARCHAR(40) NOT NULL DEFAULT 'MEMBRO',
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (department_id, user_id),
    KEY idx_wiki_members_user (user_id, ativo),
    CONSTRAINT fk_wiki_member_department FOREIGN KEY (department_id) REFERENCES wiki_departments(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_member_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_categories (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    nome VARCHAR(120) NOT NULL,
    slug VARCHAR(140) NOT NULL UNIQUE,
    descricao VARCHAR(500) NULL,
    parent_id BIGINT UNSIGNED NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    ordem INT NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_wiki_category_parent FOREIGN KEY (parent_id) REFERENCES wiki_categories(id) ON DELETE SET NULL,
    KEY idx_wiki_category_active_order (ativo, ordem)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_articles (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    codigo VARCHAR(48) NOT NULL UNIQUE,
    slug VARCHAR(180) NOT NULL UNIQUE,
    department_id BIGINT UNSIGNED NULL,
    category_id BIGINT UNSIGNED NULL,
    tipo VARCHAR(32) NOT NULL,
    classificacao VARCHAR(24) NOT NULL DEFAULT 'INTERNO',
    owner_user_id BIGINT NULL,
    published_version_id BIGINT UNSIGNED NULL,
    archived_at DATETIME NULL,
    created_by VARCHAR(255) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_wiki_article_department FOREIGN KEY (department_id) REFERENCES wiki_departments(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_article_category FOREIGN KEY (category_id) REFERENCES wiki_categories(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_article_owner FOREIGN KEY (owner_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    KEY idx_wiki_article_department (department_id, archived_at),
    KEY idx_wiki_article_category (category_id, archived_at),
    KEY idx_wiki_article_published (published_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_versions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    article_id BIGINT UNSIGNED NOT NULL,
    numero INT UNSIGNED NOT NULL,
    titulo VARCHAR(240) NOT NULL,
    resumo VARCHAR(1000) NULL,
    conteudo_html MEDIUMTEXT NOT NULL,
    conteudo_texto MEDIUMTEXT NULL,
    processo_objetivo TEXT NULL,
    processo_escopo TEXT NULL,
    processo_pre_requisitos TEXT NULL,
    processo_entradas TEXT NULL,
    processo_etapas MEDIUMTEXT NULL,
    processo_responsaveis TEXT NULL,
    processo_saidas TEXT NULL,
    processo_excecoes TEXT NULL,
    processo_escalonamento TEXT NULL,
    processo_referencias TEXT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    autor_user_id BIGINT NULL,
    revisor_user_id BIGINT NULL,
    motivo_decisao VARCHAR(2000) NULL,
    data_vigencia DATETIME NULL,
    data_revisao DATE NULL,
    hash_conteudo CHAR(64) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_wiki_version_number (article_id, numero),
    KEY idx_wiki_versions_status (status, updated_at),
    FULLTEXT KEY ft_wiki_version_search (titulo, resumo, conteudo_texto),
    CONSTRAINT fk_wiki_version_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_version_author FOREIGN KEY (autor_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_version_reviewer FOREIGN KEY (revisor_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE wiki_articles
    ADD CONSTRAINT fk_wiki_article_published_version FOREIGN KEY (published_version_id) REFERENCES wiki_article_versions(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS wiki_article_approvals (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    version_id BIGINT UNSIGNED NOT NULL,
    reviewer_user_id BIGINT NOT NULL,
    decisao VARCHAR(24) NOT NULL,
    motivo VARCHAR(2000) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_wiki_approval_version (version_id, created_at),
    CONSTRAINT fk_wiki_approval_version FOREIGN KEY (version_id) REFERENCES wiki_article_versions(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_approval_reviewer FOREIGN KEY (reviewer_user_id) REFERENCES auth_usuarios(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_attachments (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    version_id BIGINT UNSIGNED NOT NULL,
    storage_key VARCHAR(500) NOT NULL UNIQUE,
    nome_original VARCHAR(255) NOT NULL,
    mime_type VARCHAR(160) NOT NULL,
    tamanho BIGINT UNSIGNED NOT NULL,
    sha256 CHAR(64) NOT NULL,
    created_by BIGINT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_wiki_attachment_version FOREIGN KEY (version_id) REFERENCES wiki_article_versions(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_attachment_user FOREIGN KEY (created_by) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    KEY idx_wiki_attachment_version (version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_favorites (
    user_id BIGINT NOT NULL,
    article_id BIGINT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, article_id),
    CONSTRAINT fk_wiki_favorite_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_favorite_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_permissions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    article_id BIGINT UNSIGNED NOT NULL,
    principal_type ENUM('USER','DEPARTMENT') NOT NULL,
    principal_id BIGINT UNSIGNED NOT NULL,
    capability ENUM('READ','EDIT','REVIEW') NOT NULL,
    created_by BIGINT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_wiki_article_permission (article_id, principal_type, principal_id, capability),
    KEY idx_wiki_article_permission_principal (principal_type, principal_id, capability),
    CONSTRAINT fk_wiki_permission_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_permission_actor FOREIGN KEY (created_by) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_tags (
    article_id BIGINT UNSIGNED NOT NULL,
    tag VARCHAR(80) NOT NULL,
    PRIMARY KEY (article_id, tag),
    KEY idx_wiki_article_tag (tag),
    CONSTRAINT fk_wiki_tag_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_relations (
    article_id BIGINT UNSIGNED NOT NULL,
    related_article_id BIGINT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (article_id, related_article_id),
    CONSTRAINT fk_wiki_relation_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_relation_related FOREIGN KEY (related_article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_views (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    article_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT NOT NULL,
    viewed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_wiki_views_article_date (article_id, viewed_at),
    KEY idx_wiki_views_user_date (user_id, viewed_at),
    CONSTRAINT fk_wiki_view_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_view_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_article_acknowledgments (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    version_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT NOT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    due_at DATETIME NULL,
    acknowledged_at DATETIME NULL,
    status ENUM('PENDING','ACKNOWLEDGED','REVOKED') NOT NULL DEFAULT 'PENDING',
    UNIQUE KEY uq_wiki_ack_version_user (version_id, user_id),
    KEY idx_wiki_ack_user_status (user_id, status, due_at),
    CONSTRAINT fk_wiki_ack_version FOREIGN KEY (version_id) REFERENCES wiki_article_versions(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_ack_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_change_requests (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    article_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT NOT NULL,
    suggestion TEXT NOT NULL,
    status ENUM('OPEN','IN_PROGRESS','ACCEPTED','REJECTED','CLOSED') NOT NULL DEFAULT 'OPEN',
    assigned_to BIGINT NULL,
    resolution VARCHAR(2000) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_wiki_change_status (status, created_at),
    CONSTRAINT fk_wiki_change_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_change_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE RESTRICT,
    CONSTRAINT fk_wiki_change_assignee FOREIGN KEY (assigned_to) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_responsibility_activities (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    activity VARCHAR(240) NOT NULL,
    descricao TEXT NULL,
    article_id BIGINT UNSIGNED NULL,
    status ENUM('DRAFT','IN_REVIEW','PUBLISHED','ARCHIVED') NOT NULL DEFAULT 'DRAFT',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    approved_by BIGINT NULL,
    approved_at DATETIME NULL,
    created_by BIGINT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_wiki_raci_article FOREIGN KEY (article_id) REFERENCES wiki_articles(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_raci_approver FOREIGN KEY (approved_by) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_raci_creator FOREIGN KEY (created_by) REFERENCES auth_usuarios(id) ON DELETE SET NULL,
    KEY idx_wiki_raci_status (status, activity)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_responsibility_roles (
    activity_id BIGINT UNSIGNED NOT NULL,
    department_id BIGINT UNSIGNED NOT NULL,
    role ENUM('R','A','C','I') NOT NULL,
    PRIMARY KEY (activity_id, department_id, role),
    CONSTRAINT fk_wiki_raci_role_activity FOREIGN KEY (activity_id) REFERENCES wiki_responsibility_activities(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_raci_role_department FOREIGN KEY (department_id) REFERENCES wiki_departments(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_learning_paths (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    nome VARCHAR(180) NOT NULL,
    descricao TEXT NULL,
    department_id BIGINT UNSIGNED NULL,
    funcao VARCHAR(120) NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_by BIGINT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_wiki_path_department FOREIGN KEY (department_id) REFERENCES wiki_departments(id) ON DELETE SET NULL,
    CONSTRAINT fk_wiki_path_creator FOREIGN KEY (created_by) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_learning_path_steps (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    path_id BIGINT UNSIGNED NOT NULL,
    version_id BIGINT UNSIGNED NOT NULL,
    ordem INT NOT NULL,
    obrigatorio TINYINT(1) NOT NULL DEFAULT 1,
    UNIQUE KEY uq_wiki_path_step_order (path_id, ordem),
    CONSTRAINT fk_wiki_path_step_path FOREIGN KEY (path_id) REFERENCES wiki_learning_paths(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_path_step_version FOREIGN KEY (version_id) REFERENCES wiki_article_versions(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_learning_progress (
    user_id BIGINT NOT NULL,
    step_id BIGINT UNSIGNED NOT NULL,
    status ENUM('PENDING','COMPLETED') NOT NULL DEFAULT 'PENDING',
    completed_at DATETIME NULL,
    PRIMARY KEY (user_id, step_id),
    CONSTRAINT fk_wiki_progress_user FOREIGN KEY (user_id) REFERENCES auth_usuarios(id) ON DELETE CASCADE,
    CONSTRAINT fk_wiki_progress_step FOREIGN KEY (step_id) REFERENCES wiki_learning_path_steps(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS wiki_audit_logs (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    actor_user_id BIGINT NULL,
    action VARCHAR(64) NOT NULL,
    entity_type VARCHAR(64) NOT NULL,
    entity_id BIGINT UNSIGNED NULL,
    version_id BIGINT UNSIGNED NULL,
    metadata JSON NULL,
    external_sent_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_wiki_audit_created (created_at),
    KEY idx_wiki_audit_external_pending (external_sent_at, created_at),
    KEY idx_wiki_audit_entity (entity_type, entity_id, created_at),
    CONSTRAINT fk_wiki_audit_actor FOREIGN KEY (actor_user_id) REFERENCES auth_usuarios(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS config_auditoria_retencao (
    id TINYINT UNSIGNED NOT NULL PRIMARY KEY,
    retencao_dias SMALLINT UNSIGNED NOT NULL DEFAULT 30,
    destino ENUM('LOCAL','EXTERNO') NOT NULL DEFAULT 'LOCAL',
    endpoint_externo VARCHAR(1000) NULL,
    protocolo_externo ENUM('GELF_HTTP') NULL,
    updated_by VARCHAR(255) NOT NULL DEFAULT 'sistema',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_auditoria_retencao_opcoes CHECK (retencao_dias IN (15,30,60,90,180,360)),
    CONSTRAINT chk_auditoria_destino_longo CHECK (retencao_dias NOT IN (180,360) OR destino='EXTERNO')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE auth_auditoria
    ADD COLUMN external_sent_at DATETIME NULL,
    ADD KEY idx_auth_auditoria_external_pending (external_sent_at, created_at);

ALTER TABLE implantacao_cofre_senhas_auditoria
    ADD COLUMN external_sent_at DATETIME NULL,
    ADD KEY idx_cofre_audit_external_pending (external_sent_at, created_at);

INSERT INTO config_auditoria_retencao (id, retencao_dias, destino, updated_by)
VALUES (1, 30, 'LOCAL', 'migration-145')
ON DUPLICATE KEY UPDATE id=VALUES(id);
