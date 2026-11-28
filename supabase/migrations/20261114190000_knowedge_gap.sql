-- Feature-isolated storage. No public/business table is altered.
CREATE SCHEMA IF NOT EXISTS knowedge_gap;

CREATE TABLE IF NOT EXISTS knowedge_gap.knowedge_gap (
    id text PRIMARY KEY,
    fingerprint text UNIQUE NOT NULL,
    question text NOT NULL,
    topic text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('missing_knowledge','retrieval_review','lookup_missing','technical_error')),
    status text NOT NULL CHECK (status IN ('open','approved','applied','verified','rejected')),
    created_at text NOT NULL,
    updated_at text NOT NULL,
    review text CHECK (review IS NULL OR jsonb_typeof(review::jsonb) = 'object')
);
CREATE TABLE IF NOT EXISTS knowedge_gap.observations (
    gap_id text NOT NULL REFERENCES knowedge_gap.knowedge_gap(id),
    session_ref text NOT NULL,
    turn_ref text NOT NULL,
    payload text NOT NULL CHECK (jsonb_typeof(payload::jsonb) = 'object'),
    PRIMARY KEY (gap_id,session_ref,turn_ref)
);
CREATE TABLE IF NOT EXISTS knowedge_gap.feedback (
    gap_id text NOT NULL REFERENCES knowedge_gap.knowedge_gap(id),
    source text NOT NULL,
    ref text NOT NULL,
    payload text NOT NULL CHECK (payload::jsonb IS NOT NULL),
    PRIMARY KEY (gap_id,source,ref)
);
CREATE TABLE IF NOT EXISTS knowedge_gap.history (
    gap_id text NOT NULL REFERENCES knowedge_gap.knowedge_gap(id),
    at text NOT NULL,
    actor text NOT NULL,
    action text NOT NULL,
    old_value text,
    new_value text,
    PRIMARY KEY (gap_id,at,actor,action)
);
CREATE TABLE IF NOT EXISTS knowedge_gap.supplements (
    gap_id text PRIMARY KEY REFERENCES knowedge_gap.knowedge_gap(id),
    topic text NOT NULL,
    sku text,
    question text NOT NULL,
    answer text NOT NULL
);
CREATE INDEX IF NOT EXISTS knowedge_gap_supplements_topic_sku ON knowedge_gap.supplements(topic,sku);
CREATE TABLE IF NOT EXISTS knowedge_gap.regression_cases (
    gap_id text PRIMARY KEY REFERENCES knowedge_gap.knowedge_gap(id),
    payload text NOT NULL CHECK (jsonb_typeof(payload::jsonb) = 'object')
);

-- Access only through the backend's PostgreSQL connection, never browser anon keys.
ALTER TABLE knowedge_gap.knowedge_gap ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowedge_gap.observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowedge_gap.feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowedge_gap.history ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowedge_gap.supplements ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowedge_gap.regression_cases ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON SCHEMA knowedge_gap FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL TABLES IN SCHEMA knowedge_gap FROM PUBLIC, anon, authenticated;
