-- Understory schema (PostgreSQL 15+). Apply with: psql "$DATABASE_URL" -f src/understory/db/schema.sql
-- Geometry is stored as GeoJSON in jsonb and handled in Python (shapely); PostGIS is not required.

CREATE TABLE IF NOT EXISTS cohorts (
  id            text PRIMARY KEY,
  name          text NOT NULL,
  region        text NOT NULL,                      -- region pack id, e.g. 'kodagu'
  commodity     text NOT NULL,
  is_demo       boolean NOT NULL DEFAULT false,
  policy_version integer NOT NULL,
  screening_profile text NOT NULL DEFAULT 'eu_map',   -- key of screening_profiles in the region pack
  recorded_at   timestamptz,                         -- set by scripts/record_replay.py: this run is the demo recording
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS plots (
  id               text PRIMARY KEY,
  cohort_id        text NOT NULL REFERENCES cohorts(id) ON DELETE CASCADE,
  producer_name    text NOT NULL,
  producer_ref     text,
  village          text,
  subdistrict      text,
  district         text,
  country          char(2) NOT NULL,
  commodity        text NOT NULL,
  declared_area_ha double precision,
  geometry         jsonb,
  source_decimals  integer,
  language         text NOT NULL DEFAULT 'en',
  state            text NOT NULL,
  flags            text[] NOT NULL DEFAULT '{}',
  ever_flagged     boolean NOT NULL DEFAULT false,
  verdict          text,
  decision         jsonb,                            -- policy Decision: rule, reasons, actions, score, policy_version
  revision         integer NOT NULL DEFAULT 1,
  narrative        jsonb,                            -- rendered AdjudicationNarrative
  challenge        jsonb,                            -- ChallengeReport
  submission       jsonb NOT NULL DEFAULT '{}',      -- the raw row or placemark as received (untrusted)
  open_requests    jsonb NOT NULL DEFAULT '[]',      -- what the grower is being asked for
  evidence_rounds  integer NOT NULL DEFAULT 0,       -- bounded: see MAX_EVIDENCE_ROUNDS
  updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS plots_cohort_state ON plots (cohort_id, state);

-- Every geometry a plot has ever had. Needed for GEOMETRY_CHANGED_AFTER_FLAG.
CREATE TABLE IF NOT EXISTS plot_revisions (
  plot_id     text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  revision    integer NOT NULL,
  geometry    jsonb,
  declared_area_ha double precision,
  origin      text NOT NULL,                         -- intake | repair:<ops> | farmer_reply
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (plot_id, revision)
);

-- Append-only audit trail. Rows are never updated or deleted by the application.
CREATE TABLE IF NOT EXISTS events (
  plot_id     text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  seq         integer NOT NULL,
  type        text NOT NULL,
  actor       text NOT NULL,
  from_state  text,
  to_state    text,
  payload     jsonb NOT NULL DEFAULT '{}',
  prev_hash   text NOT NULL,
  hash        text NOT NULL,                         -- sha256(prev_hash || canonical_json(row without hash))
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (plot_id, seq)
);
CREATE INDEX IF NOT EXISTS events_created ON events (created_at);

-- The database itself refuses to rewrite history (TRUNCATE by an owner is still possible in a test database).
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
    RETURN OLD;                                       -- cascade from deleting a whole cohort
  END IF;
  RAISE EXCEPTION 'events is append-only';
END $$;
CREATE OR REPLACE TRIGGER events_no_rewrite BEFORE UPDATE OR DELETE ON events
  FOR EACH ROW EXECUTE FUNCTION events_append_only();

CREATE TABLE IF NOT EXISTS blobs (
  id          text PRIMARY KEY,                      -- sha256 of content
  media_type  text NOT NULL,
  bytes       bytea NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS evidence (
  id            text PRIMARY KEY,
  plot_id       text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  kind          text NOT NULL,
  tool          text NOT NULL,
  inputs_sha256 text NOT NULL,
  payload       jsonb NOT NULL,
  blob_ids      text[] NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS evidence_plot ON evidence (plot_id);
-- Same tool + same inputs = same result: the cache that makes steps idempotent and resumable.
CREATE UNIQUE INDEX IF NOT EXISTS evidence_cache ON evidence (plot_id, tool, inputs_sha256);

CREATE TABLE IF NOT EXISTS facts (
  plot_id     text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  id          text NOT NULL,                         -- e.g. 's2.persistent_loss_ha'
  value       jsonb NOT NULL,
  unit        text NOT NULL DEFAULT '',
  decimals    integer NOT NULL DEFAULT 2,
  evidence_id text NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
  PRIMARY KEY (plot_id, id)
);

-- Durable work queue. Workers claim with:
--   UPDATE jobs SET status='running', locked_by=$1, locked_at=now(), attempts=attempts+1
--   WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= now()
--               ORDER BY priority, id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *;
CREATE TABLE IF NOT EXISTS jobs (
  id           bigserial PRIMARY KEY,
  plot_id      text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  step         text NOT NULL,                        -- intake | geo | screen | evidence | adjudicate | outreach | reply | timeout | package
  status       text NOT NULL DEFAULT 'queued',       -- queued | running | done | dead
  priority     integer NOT NULL DEFAULT 100,
  attempts     integer NOT NULL DEFAULT 0,
  max_attempts integer NOT NULL DEFAULT 4,
  waits        integer NOT NULL DEFAULT 0,           -- times an outside source was down: not counted as attempts
  run_after    timestamptz NOT NULL DEFAULT now(),
  locked_by    text,
  locked_at    timestamptz,
  last_error   text,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_claim ON jobs (status, run_after, priority, id);
-- At most one live job per plot and step: enqueueing is idempotent.
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_live ON jobs (plot_id, step) WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS messages (
  id          bigserial PRIMARY KEY,
  plot_id     text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  direction   text NOT NULL,                         -- out | in
  channel     text NOT NULL DEFAULT 'simulated',     -- simulated | whatsapp
  language    text NOT NULL,
  body        text NOT NULL,
  english_gloss text,
  blob_ids    text[] NOT NULL DEFAULT '{}',
  processed   boolean NOT NULL DEFAULT false,        -- inbound only: set once the reply step has read it
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reviews (
  id            bigserial PRIMARY KEY,
  plot_id       text NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
  reviewer      text NOT NULL,
  decision      text NOT NULL,                       -- approve | reject | request_evidence
  justification text NOT NULL,                       -- required; an override of FLAG_UPHELD is refused without it
  verdict_at_review text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Reviewer decisions kept as precedents and retrieved for similar cases.
CREATE TABLE IF NOT EXISTS precedents (
  id          bigserial PRIMARY KEY,
  region      text NOT NULL,
  features    jsonb NOT NULL,                        -- flags, change metrics, document kinds
  verdict     text NOT NULL,
  decision    text NOT NULL,
  justification text NOT NULL,
  -- Set in demo mode, where anyone may review: the text then reaches no other cohort, and is deleted with this one.
  cohort_id   text REFERENCES cohorts(id) ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per model call: the source of every cost and latency figure we report.
CREATE TABLE IF NOT EXISTS llm_calls (
  id            bigserial PRIMARY KEY,
  plot_id       text,
  agent         text NOT NULL,
  model         text NOT NULL,
  input_tokens  integer NOT NULL,
  output_tokens integer NOT NULL,
  latency_ms    integer NOT NULL,
  retries       integer NOT NULL DEFAULT 0,
  outcome       text NOT NULL,                       -- ok | schema_repair | schema_fail | rate_limited | error
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Live runs started by visitors, for the daily and per-visitor caps. The address is stored only as a salted hash.
CREATE TABLE IF NOT EXISTS live_runs (
  id          bigserial PRIMARY KEY,
  visitor     text NOT NULL,
  plots       integer NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS live_runs_created ON live_runs (created_at);

CREATE TABLE IF NOT EXISTS tool_calls (
  id          bigserial PRIMARY KEY,
  plot_id     text,
  tool        text NOT NULL,
  latency_ms  integer NOT NULL,
  cache_hit   boolean NOT NULL,
  outcome     text NOT NULL,                         -- ok | timeout | fallback | error
  source      text,                                  -- which data source answered (primary or fallback)
  created_at  timestamptz NOT NULL DEFAULT now()
);
