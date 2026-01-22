CREATE SCHEMA IF NOT EXISTS submissions;

CREATE TABLE IF NOT EXISTS submissions.runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant text NOT NULL,
    idempotency_key text NOT NULL,
    request_hash text NOT NULL,
    params jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant, idempotency_key)
);

-- One row per run that still needs a Workflow. Written in the same transaction as the run.
CREATE TABLE IF NOT EXISTS submissions.outbox (
    run_id uuid PRIMARY KEY REFERENCES submissions.runs (id),
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    last_error text,
    dispatched_at timestamptz
);

CREATE INDEX IF NOT EXISTS outbox_pending ON submissions.outbox (next_attempt_at)
    WHERE dispatched_at IS NULL;
