-- =====================================================================
-- EDXSO AI Content Studio Demo - Core Schema & Credit Ledger Invariants
-- Credit safety architecture adapted from the candidate's LedgerSwitch
-- project (append-only ledger, partial unique settlement index, atomic
-- idempotent state transitions).
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email         TEXT        NOT NULL UNIQUE,
    full_name     TEXT        NOT NULL,
    password_hash TEXT        NOT NULL,
    role          TEXT        NOT NULL DEFAULT 'creator' CHECK (role IN ('creator', 'admin')),
    is_synthetic  BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS accounts (
    user_id    UUID        PRIMARY KEY REFERENCES users (id) ON DELETE RESTRICT,
    available  INTEGER     NOT NULL DEFAULT 0 CHECK (available >= 0),
    reserved   INTEGER     NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS jobs (
    id                     UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                UUID        NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    idempotency_key        TEXT        NOT NULL,
    request_hash           TEXT        NOT NULL,
    product_name           TEXT        NOT NULL,
    target_audience        TEXT        NOT NULL DEFAULT 'K-12 Schools',
    prompt                 TEXT        NOT NULL,
    simulated_duration_sec INTEGER     NOT NULL CHECK (simulated_duration_sec >= 1),
    simulate_fail_times    INTEGER     NOT NULL DEFAULT 0 CHECK (simulate_fail_times >= 0),
    status                 TEXT        NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempts               INTEGER     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts           INTEGER     NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    celery_task_id         TEXT,
    error_message          TEXT,
    result_summary         JSONB,
    request_id             TEXT,
    enqueued_at            TIMESTAMPTZ,
    started_at             TIMESTAMPTZ,
    finished_at            TIMESTAMPTZ,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS jobs_user_created_idx ON jobs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS jobs_status_updated_idx ON jobs (status, updated_at);
CREATE INDEX IF NOT EXISTS jobs_open_idx ON jobs (status, created_at) WHERE status IN ('queued', 'running');

-- Append-only credit ledger (modeled after LedgerSwitch).
-- Every credit movement is recorded immutably; corrections add new rows.
CREATE TABLE IF NOT EXISTS credit_ledger (
    id         BIGSERIAL   PRIMARY KEY,
    user_id    UUID        NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    job_id     UUID        REFERENCES jobs (id) ON DELETE RESTRICT,
    entry_type TEXT        NOT NULL CHECK (entry_type IN ('grant', 'reserve', 'capture', 'release')),
    amount     INTEGER     NOT NULL CHECK (amount > 0),
    reference  TEXT        NOT NULL UNIQUE,
    note       TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS credit_ledger_user_idx ON credit_ledger (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS credit_ledger_job_idx ON credit_ledger (job_id) WHERE job_id IS NOT NULL;

-- Guarantees at most ONE reserve and at most ONE settlement (capture OR release) per job,
-- preventing double-charging or double-refunding under retries or worker crashes.
CREATE UNIQUE INDEX IF NOT EXISTS credit_ledger_one_reserve_per_job
    ON credit_ledger (job_id) WHERE entry_type = 'reserve' AND job_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS credit_ledger_one_settlement_per_job
    ON credit_ledger (job_id) WHERE entry_type IN ('capture', 'release') AND job_id IS NOT NULL;

-- Append-only protection on credit_ledger (matches LedgerSwitch invariant)
CREATE OR REPLACE FUNCTION forbid_credit_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'credit_ledger is append-only: % is not permitted', TG_OP
        USING ERRCODE = '42501';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS credit_ledger_no_update_delete ON credit_ledger;
CREATE TRIGGER credit_ledger_no_update_delete
    BEFORE UPDATE OR DELETE ON credit_ledger
    FOR EACH ROW EXECUTE FUNCTION forbid_credit_ledger_mutation();

DROP TRIGGER IF EXISTS credit_ledger_no_truncate ON credit_ledger;
CREATE TRIGGER credit_ledger_no_truncate
    BEFORE TRUNCATE ON credit_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION forbid_credit_ledger_mutation();
