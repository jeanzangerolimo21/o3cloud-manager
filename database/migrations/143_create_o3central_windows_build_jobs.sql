CREATE TABLE IF NOT EXISTS o3central_windows_build_jobs (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    uuid CHAR(36) NOT NULL,
    ticket_id BIGINT NOT NULL,
    versao VARCHAR(30) NOT NULL,
    status ENUM('PENDENTE', 'EM_BUILD', 'PRONTO', 'FALHA', 'CANCELADO') NOT NULL DEFAULT 'PENDENTE',
    payload_criptografado MEDIUMBLOB NULL,
    worker_id VARCHAR(120) NULL,
    lease_ate DATETIME NULL,
    tentativas INT UNSIGNED NOT NULL DEFAULT 0,
    arquivo_nome VARCHAR(255) NULL,
    arquivo_sha256 CHAR(64) NULL,
    arquivo_tamanho BIGINT UNSIGNED NULL,
    caminho_artefato VARCHAR(500) NULL,
    erro_codigo VARCHAR(80) NULL,
    created_by VARCHAR(255) NULL,
    started_at DATETIME NULL,
    completed_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_o3central_windows_build_uuid (uuid),
    UNIQUE KEY uq_o3central_windows_build_ticket (ticket_id),
    KEY idx_o3central_windows_build_claim (status, lease_ate, id),
    CONSTRAINT fk_o3central_windows_build_ticket
        FOREIGN KEY (ticket_id) REFERENCES o3central_tickets(id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
