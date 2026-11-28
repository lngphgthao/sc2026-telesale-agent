CREATE SCHEMA sc2026_eval;
REVOKE ALL ON SCHEMA sc2026_eval FROM PUBLIC;
CREATE TABLE sc2026_eval.environment (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    environment_id text NOT NULL,
    reference_sha256 text NOT NULL,
    data_schema text NOT NULL
);
CREATE TABLE sc2026_eval.scenarios (
    context_id text PRIMARY KEY,
    run_id text NOT NULL,
    config text NOT NULL CHECK (config IN ('full', 'baseline_no_memory')),
    scenario_id text NOT NULL,
    customer_ids jsonb NOT NULL,
    identity_json jsonb NOT NULL,
    request_hash text NOT NULL,
    UNIQUE (run_id, config, scenario_id)
);
CREATE TABLE sc2026_eval.calls (
    context_id text NOT NULL REFERENCES sc2026_eval.scenarios(context_id),
    call text NOT NULL CHECK (call IN ('call_1', 'call_2', 'call_3')),
    session_id text NOT NULL UNIQUE REFERENCES public.conversation_sessions(session_id),
    call_date date NOT NULL,
    channel text NOT NULL,
    identity_json jsonb NOT NULL,
    request_hash text NOT NULL,
    PRIMARY KEY (context_id, call)
);
CREATE TABLE sc2026_eval.requests (
    context_id text NOT NULL,
    call text NOT NULL,
    turn integer NOT NULL CHECK (turn > 0),
    request_hash text NOT NULL,
    state text NOT NULL CHECK (state IN ('running', 'succeeded', 'failed_indeterminate')),
    response_json jsonb,
    error text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    PRIMARY KEY (context_id, call, turn),
    FOREIGN KEY (context_id, call) REFERENCES sc2026_eval.calls(context_id, call)
);
ALTER TABLE sc2026_eval.environment ENABLE ROW LEVEL SECURITY;
ALTER TABLE sc2026_eval.scenarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE sc2026_eval.calls ENABLE ROW LEVEL SECURITY;
ALTER TABLE sc2026_eval.requests ENABLE ROW LEVEL SECURITY;
