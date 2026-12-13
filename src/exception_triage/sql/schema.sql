-- Schema for the synthetic reporting-exception database.
-- Everything in it is invented. Tables prefixed gt_ hold ground truth and are
-- read only by the evaluation.

CREATE TABLE business_days (
    day_idx INTEGER PRIMARY KEY,
    d       TEXT NOT NULL UNIQUE
);

CREATE TABLE source_systems (
    system_id   TEXT PRIMARY KEY,
    asset_class TEXT NOT NULL
);

CREATE TABLE transactions (
    txn_id           TEXT PRIMARY KEY,
    uti              TEXT NOT NULL,
    action_type      TEXT NOT NULL,
    reporting_lei    TEXT,
    counterparty_lei TEXT,
    source_system    TEXT NOT NULL REFERENCES source_systems (system_id),
    asset_class      TEXT NOT NULL,
    venue            TEXT,
    notional         REAL,
    currency         TEXT,
    price            REAL,
    trade_date       TEXT NOT NULL,
    maturity_date    TEXT,
    report_ts        TEXT NOT NULL,
    version          INTEGER NOT NULL DEFAULT 1,
    corrected_ts     TEXT
);
CREATE INDEX ix_txn_uti ON transactions (uti);
CREATE INDEX ix_txn_system ON transactions (source_system);

CREATE TABLE transaction_versions (
    txn_id           TEXT NOT NULL,
    version          INTEGER NOT NULL,
    uti              TEXT NOT NULL,
    action_type      TEXT NOT NULL,
    reporting_lei    TEXT,
    counterparty_lei TEXT,
    source_system    TEXT NOT NULL,
    asset_class      TEXT NOT NULL,
    venue            TEXT,
    notional         REAL,
    currency         TEXT,
    price            REAL,
    trade_date       TEXT NOT NULL,
    maturity_date    TEXT,
    report_ts        TEXT NOT NULL,
    corrected_ts     TEXT,
    valid_to_ts      TEXT NOT NULL,
    PRIMARY KEY (txn_id, version)
);

CREATE TABLE fx_rates (
    currency TEXT PRIMARY KEY,
    usd_rate REAL NOT NULL
);

CREATE TABLE known_issues (
    issue_id       TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    root_cause     TEXT NOT NULL,
    scope_systems  TEXT NOT NULL,  -- JSON list
    rejection_code TEXT NOT NULL,
    remediation    TEXT NOT NULL,
    owner_team     TEXT NOT NULL,
    approver       TEXT NOT NULL,
    population_sql TEXT NOT NULL   -- path relative to the sql/ folder
);

CREATE TABLE exceptions (
    exception_id   TEXT PRIMARY KEY,
    txn_id         TEXT NOT NULL,
    source_system  TEXT NOT NULL,
    rejection_code TEXT NOT NULL,
    message        TEXT NOT NULL,
    raised_ts      TEXT NOT NULL,
    batch          TEXT NOT NULL CHECK (batch IN ('history', 'new'))
);
CREATE INDEX ix_exc_txn ON exceptions (txn_id);

CREATE TABLE exception_issue_links (
    exception_id TEXT PRIMARY KEY REFERENCES exceptions (exception_id),
    issue_id     TEXT NOT NULL REFERENCES known_issues (issue_id),
    linked_by    TEXT NOT NULL,
    linked_ts    TEXT NOT NULL
);

CREATE TABLE triage_results (
    exception_id       TEXT PRIMARY KEY,
    status             TEXT NOT NULL CHECK (status IN ('auto_linked', 'needs_review', 'unknown')),
    predicted_issue_id TEXT,
    confidence         REAL NOT NULL,
    lookalike_issue_id TEXT,
    reasons            TEXT NOT NULL,
    evidence           TEXT NOT NULL,
    narrative          TEXT NOT NULL,
    created_ts         TEXT NOT NULL
);

CREATE TABLE investigation_items (
    exception_id       TEXT PRIMARY KEY,
    txn_id             TEXT NOT NULL,
    source_system      TEXT NOT NULL,
    inferred_code      TEXT NOT NULL,
    lookalike_issue_id TEXT,
    raised_ts          TEXT NOT NULL
);

CREATE TABLE remediation_requests (
    request_id            TEXT PRIMARY KEY,
    issue_id              TEXT NOT NULL,
    impacted_count        INTEGER NOT NULL,
    impacted_notional_usd REAL NOT NULL,
    requires_approval     INTEGER NOT NULL,
    required_approver     TEXT,
    status                TEXT NOT NULL
        CHECK (status IN ('not_required', 'pending', 'approved', 'rejected')),
    decided_by            TEXT,
    decided_ts            TEXT,
    comment               TEXT,
    created_ts            TEXT NOT NULL
);

CREATE TABLE audit_log (
    audit_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    exception_id TEXT,
    issue_id     TEXT,
    stage        TEXT NOT NULL,
    actor        TEXT NOT NULL,
    detail       TEXT NOT NULL
);

CREATE TABLE gt_transaction_defect (
    txn_id    TEXT PRIMARY KEY,
    family    TEXT NOT NULL,
    corrected INTEGER NOT NULL
);

CREATE TABLE gt_exception_family (
    exception_id TEXT PRIMARY KEY,
    family       TEXT NOT NULL
);
