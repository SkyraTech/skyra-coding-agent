CREATE TABLE skyra_code.coding_model_bindings (
    binding_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_actor varchar(128) NOT NULL,
    project_id varchar(64) NOT NULL,
    model_id uuid NOT NULL REFERENCES skyra_code.provider_models(model_id) ON DELETE RESTRICT,
    credential_id uuid NOT NULL REFERENCES skyra_code.provider_credentials(credential_id) ON DELETE RESTRICT,
    credential_revision bigint NOT NULL,
    provider_revision bigint NOT NULL,
    model_code varchar(160) NOT NULL,
    provider_code varchar(64) NOT NULL,
    max_output_tokens integer NOT NULL CHECK (max_output_tokens BETWEEN 256 AND 8192),
    timeout_seconds integer NOT NULL CHECK (timeout_seconds BETWEEN 15 AND 120),
    request_id uuid NOT NULL,
    request_sha256 char(64) NOT NULL,
    binding_sha256 char(64) NOT NULL,
    is_enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    disabled_at timestamptz,
    UNIQUE(owner_actor,project_id,request_id)
);
COMMENT ON TABLE skyra_code.coding_model_bindings IS
'Immutable owner/project model and protected-key revision pins. Registration grants no model-call or source access budget.';
