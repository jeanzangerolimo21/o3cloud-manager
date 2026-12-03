CREATE TABLE IF NOT EXISTS o3central_gateways (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    cliente_id BIGINT NOT NULL,
    ambiente_id BIGINT NULL,
    nome VARCHAR(150) NOT NULL,
    endpoint_publico VARCHAR(320) NOT NULL,
    endereco_escuta VARCHAR(320) NOT NULL,
    portal_url VARCHAR(500) NULL,
    gateway_token_hash CHAR(64) NULL,
    host_public_key TEXT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDENTE',
    versao VARCHAR(40) NULL,
    last_seen_at DATETIME NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_by VARCHAR(180) NULL,
    updated_by VARCHAR(180) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_o3central_gateways_cliente (cliente_id, ativo),
    KEY idx_o3central_gateways_ambiente (ambiente_id),
    KEY idx_o3central_gateways_status (status, last_seen_at),
    KEY idx_o3central_gateways_endpoint (endpoint_publico),
    CONSTRAINT fk_o3central_gateway_cliente FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_gateway_ambiente FOREIGN KEY (ambiente_id) REFERENCES ambientes(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_gateway_redes (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    gateway_id BIGINT NOT NULL,
    cidr VARCHAR(64) NOT NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_o3central_gateway_rede (gateway_id, cidr),
    KEY idx_o3central_gateway_redes_ativo (gateway_id, ativo),
    CONSTRAINT fk_o3central_rede_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_servicos (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    gateway_id BIGINT NOT NULL,
    cliente_id BIGINT NOT NULL,
    ambiente_id BIGINT NULL,
    proxmox_inventory_id BIGINT NULL,
    origem VARCHAR(20) NOT NULL DEFAULT 'MANUAL',
    nome VARCHAR(120) NOT NULL,
    ip_destino VARCHAR(45) NOT NULL,
    porta_destino INT NOT NULL,
    porta_local INT NOT NULL,
    protocolo VARCHAR(10) NOT NULL DEFAULT 'TCP',
    tipo VARCHAR(30) NOT NULL DEFAULT 'TCP',
    snapshot_origem JSON NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    created_by VARCHAR(180) NULL,
    updated_by VARCHAR(180) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_o3central_servicos_gateway (gateway_id, ativo),
    KEY idx_o3central_servicos_cliente (cliente_id, ativo),
    KEY idx_o3central_servicos_ambiente (ambiente_id),
    KEY idx_o3central_servicos_proxmox (proxmox_inventory_id),
    CONSTRAINT fk_o3central_servico_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_servico_cliente FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_servico_ambiente FOREIGN KEY (ambiente_id) REFERENCES ambientes(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_servico_proxmox FOREIGN KEY (proxmox_inventory_id) REFERENCES proxmox_vm_inventory(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_terminais (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    gateway_id BIGINT NOT NULL,
    cliente_id BIGINT NOT NULL,
    hostname VARCHAR(253) NOT NULL,
    local_ip VARCHAR(45) NULL,
    os VARCHAR(120) NULL,
    agent_version VARCHAR(40) NULL,
    public_key TEXT NULL,
    token_hash CHAR(64) NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'CADASTRADO',
    last_seen_at DATETIME NULL,
    revogado_at DATETIME NULL,
    revogado_por VARCHAR(180) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_o3central_terminais_gateway (gateway_id, status),
    KEY idx_o3central_terminais_cliente (cliente_id, status),
    KEY idx_o3central_terminais_last_seen (last_seen_at),
    CONSTRAINT fk_o3central_terminal_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_terminal_cliente FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_terminal_servicos (
    terminal_id BIGINT NOT NULL,
    servico_id BIGINT NOT NULL,
    gateway_id BIGINT NOT NULL,
    cliente_id BIGINT NOT NULL,
    posicao INT NOT NULL DEFAULT 0,
    concedido_por VARCHAR(180) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    revogado_at DATETIME NULL,
    PRIMARY KEY (terminal_id, servico_id),
    KEY idx_o3central_terminal_servicos_gateway (gateway_id),
    KEY idx_o3central_terminal_servicos_cliente (cliente_id),
    CONSTRAINT fk_o3central_ts_terminal FOREIGN KEY (terminal_id) REFERENCES o3central_terminais(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ts_servico FOREIGN KEY (servico_id) REFERENCES o3central_servicos(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ts_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ts_cliente FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_tickets (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    gateway_id BIGINT NOT NULL,
    cliente_id BIGINT NOT NULL,
    token_hash CHAR(64) NOT NULL UNIQUE,
    tipo VARCHAR(30) NOT NULL,
    plataforma VARCHAR(30) NULL,
    expires_at DATETIME NOT NULL,
    max_instalacoes INT NOT NULL DEFAULT 1,
    total_instalacoes INT NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL DEFAULT 'ATIVO',
    created_by VARCHAR(180) NULL,
    revogado_at DATETIME NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_o3central_tickets_gateway (gateway_id, status),
    KEY idx_o3central_tickets_expira (status, expires_at),
    CONSTRAINT fk_o3central_ticket_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ticket_cliente FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_ticket_servicos (
    ticket_id BIGINT NOT NULL,
    servico_id BIGINT NOT NULL,
    gateway_id BIGINT NOT NULL,
    posicao INT NOT NULL DEFAULT 0,
    PRIMARY KEY (ticket_id, servico_id),
    KEY idx_o3central_ticket_servicos_gateway (gateway_id),
    CONSTRAINT fk_o3central_ticket_servico_ticket FOREIGN KEY (ticket_id) REFERENCES o3central_tickets(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ticket_servico_servico FOREIGN KEY (servico_id) REFERENCES o3central_servicos(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_o3central_ticket_servico_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_gateway_reports (
    gateway_id BIGINT PRIMARY KEY,
    received_at DATETIME NOT NULL,
    versao VARCHAR(40) NULL,
    terminais_total INT NOT NULL DEFAULT 0,
    sessoes_total INT NOT NULL DEFAULT 0,
    payload_json JSON NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_o3central_report_gateway FOREIGN KEY (gateway_id) REFERENCES o3central_gateways(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS o3central_jobs_execucoes (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    uuid CHAR(36) NOT NULL UNIQUE,
    job_key VARCHAR(80) NOT NULL,
    status VARCHAR(30) NOT NULL,
    lock_owner VARCHAR(180) NULL,
    iniciada_em DATETIME NOT NULL,
    finalizada_em DATETIME NULL,
    itens_lidos INT NOT NULL DEFAULT 0,
    itens_alterados INT NOT NULL DEFAULT 0,
    erros INT NOT NULL DEFAULT 0,
    mensagem TEXT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    KEY idx_o3central_jobs_key_inicio (job_key, iniciada_em),
    KEY idx_o3central_jobs_status (status, iniciada_em)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
