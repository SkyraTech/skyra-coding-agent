ALTER TABLE skyra_code.model_providers ADD COLUMN model_discovery_sequence bigint NOT NULL DEFAULT 0;
CREATE TABLE skyra_code.provider_models (
    model_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES skyra_code.model_providers(provider_id) ON DELETE RESTRICT,
    model_code varchar(160) NOT NULL CHECK (model_code ~ '^[a-zA-Z0-9][a-zA-Z0-9./:_-]{0,159}$'),
    display_name varchar(200) NOT NULL,
    input_token_limit bigint CHECK (input_token_limit BETWEEN 1 AND 9007199254740991),
    output_token_limit bigint CHECK (output_token_limit BETWEEN 1 AND 9007199254740991),
    supports_reasoning boolean,
    published_tokens_per_second integer CHECK (published_tokens_per_second > 0),
    documentation_url varchar(500),
    documentation_verified_at date,
    is_available boolean NOT NULL DEFAULT true,
    discovered_at timestamptz NOT NULL,
    metadata_source varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider_id,model_code)
);
COMMENT ON TABLE skyra_code.provider_models IS
'Discovered text-model metadata; published throughput is not measured request latency. No account-price/free-tier claims.';
