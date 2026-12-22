CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    input_payload JSONB NOT NULL,
    status TEXT NOT NULL, -- QUEUED | RUNNING | WAITING_APPROVAL | COMPLETED | FAILED
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Added after the first release; ALTER also upgrades existing databases.
ALTER TABLE runs ADD COLUMN IF NOT EXISTS final_answer TEXT;

CREATE TABLE IF NOT EXISTS steps (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    step_no INT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL, -- "{run_id}-step{step_no}"
    action TEXT,
    llm_plan JSONB,                       -- Saved before policy/tool call for LLM Replay
    result JSONB,
    status TEXT NOT NULL,                 -- PLANNED | IN_PROGRESS | COMPLETED | FAILED
    attempt_count INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, step_no)
);

CREATE TABLE IF NOT EXISTS trajectory (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    step_no INT NOT NULL,
    event_type TEXT NOT NULL,             -- LLM_PLAN | POLICY | TOOL_CALL | RETRY | APPROVAL
    payload JSONB NOT NULL,
    latency_ms INT,
    cost_usd NUMERIC(10, 6),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_runs_status_updated ON runs(status, updated_at);
