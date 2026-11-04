CREATE TABLE skyra_code.model_providers (
    provider_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_actor varchar(128) NOT NULL CHECK (length(btrim(owner_actor)) > 0),
    provider_code varchar(64) NOT NULL CHECK (provider_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    display_name varchar(120) NOT NULL CHECK (display_name = btrim(display_name) AND length(display_name) > 0),
    adapter_key varchar(48) NOT NULL,
    base_url varchar(2048) NOT NULL,
    is_enabled boolean NOT NULL DEFAULT false,
    revision bigint NOT NULL DEFAULT 0 CHECK (revision BETWEEN 0 AND 9007199254740991),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_request_id uuid NOT NULL,
    created_request_sha256 char(64) NOT NULL,
    last_request_id uuid NOT NULL,
    last_request_sha256 char(64) NOT NULL,
    UNIQUE (owner_actor, provider_code),
    UNIQUE (owner_actor, created_request_id),
    UNIQUE (owner_actor, last_request_id)
);
COMMENT ON TABLE skyra_code.model_providers IS
'Non-secret owner-scoped provider catalogue; no API keys, execution grants or model bindings.';
