CREATE TABLE skyra_code.provider_credentials (
    credential_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES skyra_code.model_providers(provider_id) ON DELETE RESTRICT,
    key_slot varchar(64) NOT NULL CHECK (key_slot ~ '^[A-Z][A-Z0-9_]{0,63}$'),
    key_ciphertext text NOT NULL,
    protection_scheme varchar(32) NOT NULL DEFAULT 'windows_dpapi_v1' CHECK (protection_scheme = 'windows_dpapi_v1'),
    key_sha256 char(64) NOT NULL,
    is_enabled boolean NOT NULL DEFAULT true,
    revision bigint NOT NULL DEFAULT 0 CHECK (revision BETWEEN 0 AND 9007199254740991),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider_id, key_slot)
);
COMMENT ON TABLE skyra_code.provider_credentials IS
'Windows-user DPAPI protected API keys. Ciphertext and hashes are never returned by public APIs.';
