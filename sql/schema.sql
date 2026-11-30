-- Calder Hollis ABM. One row per fact the pipeline keeps.
-- Dates are ISO text (YYYY-MM-DD) so comparisons stay in calendar order.

CREATE TABLE pipeline_runs (
  run_id INTEGER PRIMARY KEY,
  variant TEXT NOT NULL,
  started_at TEXT NOT NULL,
  review_dates TEXT NOT NULL
);

CREATE TABLE programs (
  program_id TEXT PRIMARY KEY,
  program_name TEXT NOT NULL,
  spend INTEGER NOT NULL
);

CREATE TABLE raw_records (
  raw_id INTEGER PRIMARY KEY,
  source_file TEXT NOT NULL,
  source_row INTEGER NOT NULL,
  payload_json TEXT NOT NULL
);

CREATE TABLE records (
  record_id INTEGER PRIMARY KEY,
  raw_id INTEGER,
  source_file TEXT NOT NULL,
  record_type TEXT NOT NULL,
  occurred_at TEXT,
  received_at TEXT,
  account_name TEXT,
  domain TEXT,
  email TEXT,
  person_name TEXT,
  role TEXT,
  program_id TEXT,
  signal_hint TEXT,
  opportunity_id TEXT,
  attributes_json TEXT
);

CREATE TABLE data_quality_issues (
  issue_id INTEGER PRIMARY KEY,
  raw_id INTEGER,
  record_id INTEGER,
  issue_code TEXT NOT NULL,
  severity TEXT NOT NULL,
  detail TEXT NOT NULL,
  source_file TEXT,
  occurred_at TEXT
);

CREATE TABLE accounts (
  account_id TEXT PRIMARY KEY,
  account_name TEXT NOT NULL,
  domain TEXT,
  tier TEXT,
  relationship TEXT,
  on_target_list INTEGER NOT NULL DEFAULT 1,
  industry TEXT,
  annual_revenue INTEGER,
  employee_count INTEGER,
  geography TEXT,
  tech_budget INTEGER,
  company_size TEXT,
  created_from TEXT,
  owner TEXT
);

CREATE TABLE account_aliases (
  alias_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  alias TEXT NOT NULL,
  confidence TEXT NOT NULL
);

CREATE TABLE identity_matches (
  match_id INTEGER PRIMARY KEY,
  record_id INTEGER NOT NULL,
  account_id TEXT,
  method TEXT NOT NULL,
  confidence TEXT NOT NULL,
  score REAL,
  detail TEXT
);

CREATE TABLE contacts (
  contact_id INTEGER PRIMARY KEY,
  account_id TEXT,
  person_name TEXT,
  role TEXT,
  email TEXT,
  decision_maker INTEGER DEFAULT 0,
  influential INTEGER DEFAULT 0,
  stale INTEGER DEFAULT 0,
  left_date TEXT,
  seen_by_marketing INTEGER DEFAULT 0
);

CREATE TABLE opportunities (
  opportunity_id TEXT PRIMARY KEY,
  account_id TEXT,
  opportunity_name TEXT,
  fee INTEGER,
  contract_type TEXT,
  practice TEXT,
  opened_at TEXT
);

CREATE TABLE signals (
  signal_id INTEGER PRIMARY KEY,
  account_id TEXT,
  record_id INTEGER,
  opportunity_id TEXT,
  signal_type TEXT NOT NULL,
  occurred_at TEXT,
  received_at TEXT,
  program_id TEXT,
  person_name TEXT,
  role TEXT,
  match_confidence TEXT,
  counts_for_stage INTEGER NOT NULL DEFAULT 0,
  source_file TEXT,
  summary TEXT,
  attributes_json TEXT
);

CREATE TABLE notes_findings (
  finding_id INTEGER PRIMARY KEY,
  record_id INTEGER,
  account_id TEXT,
  note_id TEXT,
  occurred_at TEXT,
  category TEXT NOT NULL,
  phrase TEXT,
  signal_type TEXT,
  sentence TEXT
);

CREATE TABLE account_assessments (
  assessment_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  stage TEXT NOT NULL,
  stage_rule TEXT,
  trend TEXT NOT NULL,
  trend_rule TEXT,
  confidence TEXT NOT NULL,
  confidence_rules TEXT,
  attention TEXT,
  primary_opportunity_id TEXT,
  land_expand_note TEXT,
  flags_json TEXT NOT NULL,
  quiet_days INTEGER,
  priority_score INTEGER,
  priority_band TEXT,
  icp_fit TEXT,
  priority_json TEXT,
  UNIQUE (account_id, review_date)
);

CREATE TABLE stage_history (
  history_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  occurred_at TEXT,
  stage TEXT NOT NULL,
  rule_id TEXT
);

CREATE TABLE decision_evidence (
  evidence_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  decision TEXT NOT NULL,
  rule_id TEXT,
  signal_id INTEGER
);

CREATE INDEX idx_decision_evidence ON decision_evidence (account_id, review_date, decision);

CREATE TABLE statements (
  statement_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  kind TEXT NOT NULL,
  rule_id TEXT,
  text TEXT NOT NULL,
  citation TEXT
);

CREATE TABLE recommendations (
  recommendation_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  action_id TEXT NOT NULL,
  title TEXT NOT NULL,
  who TEXT,
  channel TEXT,
  reason TEXT NOT NULL,
  confidence TEXT,
  UNIQUE (account_id, review_date)
);

CREATE TABLE ai_drafts (
  draft_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  action_id TEXT NOT NULL,
  model TEXT,
  prompt_version TEXT,
  status TEXT NOT NULL,
  summary TEXT,
  reasons_json TEXT,
  open_question_ids TEXT,
  cited_ids TEXT,
  problems TEXT,
  label TEXT,
  UNIQUE (account_id, review_date)
);

CREATE TABLE measurements (
  measurement_id INTEGER PRIMARY KEY,
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  window_days INTEGER NOT NULL,
  signal_count INTEGER NOT NULL,
  meeting_count INTEGER NOT NULL,
  summary TEXT NOT NULL
);

CREATE TABLE outcome_comparisons (
  comparison_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  program_id TEXT NOT NULL,
  comparison TEXT NOT NULL,
  touched_outcome INTEGER,
  touched_total INTEGER,
  other_outcome INTEGER,
  other_total INTEGER,
  gap_points REAL,
  fisher_p REAL,
  too_few INTEGER,
  possible_chance INTEGER,
  direction TEXT,
  detail TEXT
);

CREATE TABLE budget_recommendations (
  budget_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  program_id TEXT NOT NULL,
  evidence_level TEXT NOT NULL,
  verdict TEXT NOT NULL,
  direction TEXT,
  spend INTEGER,
  text TEXT NOT NULL,
  UNIQUE (review_date, program_id)
);

CREATE TABLE credit_allocations (
  credit_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  program_id TEXT NOT NULL,
  credit REAL NOT NULL,
  is_top INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE executive_summary (
  summary_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  item_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  rule_id TEXT,
  text TEXT NOT NULL
);

CREATE TABLE marketing_measures (
  measure_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  scope TEXT NOT NULL,
  window_days INTEGER,
  measure_key TEXT NOT NULL,
  label TEXT NOT NULL,
  value_num REAL,
  value_text TEXT NOT NULL,
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);

CREATE TABLE failure_modes (
  failure_id INTEGER PRIMARY KEY,
  review_date TEXT NOT NULL,
  mode_id TEXT NOT NULL,
  title TEXT NOT NULL,
  account_id TEXT,
  account_name TEXT,
  occurred_at TEXT,
  detail TEXT NOT NULL
);

CREATE TABLE evaluation_results (
  evaluation_id INTEGER PRIMARY KEY,
  review_date TEXT,
  item_key TEXT NOT NULL,
  expected TEXT,
  actual TEXT,
  matched INTEGER NOT NULL,
  detail TEXT
);

CREATE INDEX idx_records_type ON records (record_type);
CREATE INDEX idx_signals_account ON signals (account_id, occurred_at);
CREATE INDEX idx_assess_review ON account_assessments (review_date, stage);
CREATE INDEX idx_statements ON statements (account_id, review_date, kind);

-- One timeline of recorded signals for each company.
CREATE VIEW account_timeline AS
SELECT
  s.account_id,
  a.account_name,
  s.occurred_at,
  s.received_at,
  s.signal_type,
  s.summary,
  s.match_confidence,
  s.program_id,
  s.person_name,
  s.role,
  s.source_file,
  s.counts_for_stage,
  s.opportunity_id
FROM signals s
LEFT JOIN accounts a ON a.account_id = s.account_id
WHERE s.account_id IS NOT NULL;

-- Tone of the words in client messages and notes (calder_abm/tone.py). A reading, not evidence:
-- nothing in the stage, trend, confidence, priority or action rules reads these two tables.
CREATE TABLE tone_readings (
  reading_id INTEGER PRIMARY KEY,
  record_id INTEGER NOT NULL,
  account_id TEXT NOT NULL,
  source TEXT NOT NULL,
  source_id TEXT,
  source_file TEXT,
  occurred_at TEXT,
  received_at TEXT,
  person_name TEXT,
  role TEXT,
  probable INTEGER NOT NULL DEFAULT 0,
  body TEXT NOT NULL,
  tone TEXT NOT NULL,
  score INTEGER NOT NULL,
  positive_words TEXT,
  negative_words TEXT
);

CREATE TABLE account_tone (
  account_id TEXT NOT NULL,
  review_date TEXT NOT NULL,
  tone TEXT NOT NULL,
  direction TEXT NOT NULL,
  basis TEXT NOT NULL,
  readings INTEGER NOT NULL,
  client_readings INTEGER NOT NULL,
  summary TEXT NOT NULL,
  PRIMARY KEY (account_id, review_date)
);
