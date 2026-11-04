CREATE TABLE skyra_code.model_probe_observations (
    observation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_actor varchar(128) NOT NULL,
    model_id uuid NOT NULL REFERENCES skyra_code.provider_models(model_id) ON DELETE RESTRICT,
    plan_sha256 char(64) NOT NULL CHECK (plan_sha256 ~ '^[0-9a-f]{64}$'),
    probe_index smallint NOT NULL CHECK (probe_index BETWEEN 0 AND 3),
    probe_kind varchar(32) NOT NULL DEFAULT 'status_json_v1' CHECK (probe_kind='status_json_v1'),
    state varchar(32) NOT NULL CHECK (state IN ('valid_json_response','unexpected_response','request_failed','preflight_failed')),
    elapsed_client_ms double precision NOT NULL CHECK (elapsed_client_ms>=0 AND elapsed_client_ms<3600000),
    provider_request_attempted boolean NOT NULL,
    error_code varchar(64),
    token_usage jsonb NOT NULL CHECK (jsonb_typeof(token_usage)='object'),
    started_at timestamptz NOT NULL,
    observed_at timestamptz NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(owner_actor,plan_sha256,probe_index),
    CHECK (observed_at>=started_at)
);
CREATE INDEX model_probe_latest ON skyra_code.model_probe_observations(owner_actor,model_id,observed_at DESC);
COMMENT ON TABLE skyra_code.model_probe_observations IS
'Host-imported single fixed-JSON request observations. Not coding quality, TTFT, throughput or free-tier proof. No raw response or key.';
