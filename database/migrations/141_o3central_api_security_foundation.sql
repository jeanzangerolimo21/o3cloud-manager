ALTER TABLE o3central_gateways
    ADD COLUMN public_key_fingerprint CHAR(64) NULL AFTER host_public_key,
    ADD COLUMN certificate_pem TEXT NULL AFTER public_key_fingerprint,
    ADD COLUMN certificate_fingerprint CHAR(64) NULL AFTER certificate_pem,
    ADD COLUMN certificate_serial VARCHAR(80) NULL AFTER certificate_fingerprint,
    ADD COLUMN certificate_expires_at DATETIME NULL AFTER certificate_serial,
    ADD UNIQUE KEY uk_o3central_gateway_certificate_fingerprint (certificate_fingerprint),
    ADD UNIQUE KEY uk_o3central_gateway_public_key_fingerprint (public_key_fingerprint);

ALTER TABLE o3central_terminais
    ADD COLUMN public_key_fingerprint CHAR(64) NULL AFTER public_key,
    ADD COLUMN certificate_pem TEXT NULL AFTER public_key_fingerprint,
    ADD COLUMN certificate_fingerprint CHAR(64) NULL AFTER certificate_pem,
    ADD COLUMN certificate_serial VARCHAR(80) NULL AFTER certificate_fingerprint,
    ADD COLUMN certificate_expires_at DATETIME NULL AFTER certificate_serial,
    ADD UNIQUE KEY uk_o3central_terminal_certificate_fingerprint (certificate_fingerprint),
    ADD UNIQUE KEY uk_o3central_terminal_public_key_fingerprint (public_key_fingerprint);

CREATE TABLE IF NOT EXISTS o3central_api_idempotencias (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    escopo VARCHAR(80) NOT NULL,
    chave_hash CHAR(64) NOT NULL,
    requisicao_hash CHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PROCESSANDO',
    resposta_criptografada LONGBLOB NULL,
    http_status INT NULL,
    expires_at DATETIME NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_o3central_idempotencia_escopo_chave (escopo, chave_hash),
    KEY idx_o3central_idempotencias_expira (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_api_rate_limits (
    escopo VARCHAR(80) NOT NULL,
    identidade_hash CHAR(64) NOT NULL,
    janela_inicio DATETIME NOT NULL,
    requisicoes INT NOT NULL DEFAULT 0,
    expires_at DATETIME NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (escopo, identidade_hash, janela_inicio),
    KEY idx_o3central_rate_limits_expira (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
