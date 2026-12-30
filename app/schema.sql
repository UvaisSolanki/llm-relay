CREATE TABLE IF NOT EXISTS api_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    key_hash text NOT NULL UNIQUE,
    rpm integer NOT NULL CHECK (rpm > 0),
    budget_nanos bigint NOT NULL CHECK (budget_nanos >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);

CREATE TABLE IF NOT EXISTS key_usage (
    key_id uuid NOT NULL REFERENCES api_keys (id),
    month date NOT NULL,
    spent_nanos bigint NOT NULL,
    PRIMARY KEY (key_id, month)
);

-- Metadata only. Prompts and answers are never stored here.
CREATE TABLE IF NOT EXISTS request_log (
    id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    key_id uuid NOT NULL REFERENCES api_keys (id),
    model text NOT NULL,
    provider text,
    status text NOT NULL,
    stream boolean NOT NULL,
    attempts jsonb NOT NULL,
    input_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    cost_nanos bigint NOT NULL,
    latency_ms integer NOT NULL,
    ttft_ms integer
);
CREATE INDEX IF NOT EXISTS request_log_created_at ON request_log (created_at DESC);

CREATE EXTENSION IF NOT EXISTS vector;

-- Only filled for requests that opt in. Holds answers and question embeddings, not question text.
CREATE TABLE IF NOT EXISTS response_cache (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    context_hash text NOT NULL,
    embedding vector(384) NOT NULL,
    answer text NOT NULL
);
CREATE INDEX IF NOT EXISTS response_cache_context ON response_cache (context_hash);
CREATE INDEX IF NOT EXISTS response_cache_created_at ON response_cache (created_at);
