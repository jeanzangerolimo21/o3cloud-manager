ALTER TABLE o3central_gateways
    ADD COLUMN policy_revision BIGINT NOT NULL DEFAULT 1 AFTER versao;

UPDATE o3central_gateways SET policy_revision = 1 WHERE policy_revision < 1;
