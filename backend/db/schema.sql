-- Home Radar SQLite schema: devices, events, alerts, traffic_logs, trust_scores

CREATE TABLE IF NOT EXISTS devices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    mac             TEXT NOT NULL UNIQUE,
    ip              TEXT,
    hostname        TEXT,
    vendor          TEXT,
    model           TEXT,
    device_type     TEXT DEFAULT 'unknown',
    fingerprint_confidence REAL DEFAULT 0,
    open_ports      TEXT,               -- JSON-encoded list of ints
    services        TEXT,               -- JSON-encoded advertised services
    discovery_sources TEXT,             -- JSON-encoded source names
    fingerprint     TEXT,               -- JSON-encoded evidence and signal scores
    trust_score     INTEGER DEFAULT 50,
    is_authorized   INTEGER DEFAULT 0,  -- 0 = pending, 1 = authorized, 2 = blocked
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    -- Group A: scores
    custom_name     TEXT,               -- household-set name (A4)
    trust_factors   TEXT,               -- JSON [{label, points}] behind trust_score (A1)
    trust_computed_at TEXT,             -- when trust_score/trust_factors were computed (A1)
    trust_status    TEXT                -- unreviewed|trusted|blocked|needs_attention (A1)
);

CREATE TABLE IF NOT EXISTS events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER REFERENCES devices(id),
    event_type      TEXT NOT NULL,      -- e.g. 'new_device', 'ip_changed', 'reconnected'
    detail          TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER REFERENCES devices(id),
    severity        TEXT NOT NULL DEFAULT 'info',  -- info | warning | critical
    title           TEXT NOT NULL,
    description     TEXT,
    is_resolved     INTEGER DEFAULT 0,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS traffic_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER REFERENCES devices(id),
    domain          TEXT,
    dest_ip         TEXT,
    bytes_sent      INTEGER DEFAULT 0,
    bytes_received  INTEGER DEFAULT 0,
    was_blocked     INTEGER DEFAULT 0,
    threat_level    TEXT DEFAULT 'none',
    threat_reason   TEXT,
    query_type      TEXT,
    block_category  TEXT,               -- why a lookup was blocked (backend/dns/categories.py)
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trust_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER REFERENCES devices(id),
    score           INTEGER NOT NULL,
    reason          TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key             TEXT PRIMARY KEY,
    value           TEXT,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS threat_cache (
    indicator       TEXT NOT NULL,
    indicator_type  TEXT NOT NULL,
    is_malicious    INTEGER NOT NULL DEFAULT 0,
    confidence      INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL,
    detail          TEXT,
    expires_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (indicator, indicator_type, source)
);

CREATE TABLE IF NOT EXISTS blocklist_metadata (
    source          TEXT PRIMARY KEY,
    domain_count    INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL,
    error           TEXT,
    updated_at      TEXT NOT NULL,
    -- Group A: scores
    last_success_at TEXT                -- last successful download of this source
);

CREATE TABLE IF NOT EXISTS cisa_kev (
    cve_id          TEXT PRIMARY KEY,
    vendor_project  TEXT,
    product         TEXT,
    vulnerability_name TEXT,
    date_added      TEXT,
    due_date        TEXT,
    ransomware_use  TEXT,
    required_action TEXT,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS behavior_baselines (
    device_id       INTEGER NOT NULL REFERENCES devices(id),
    metric          TEXT NOT NULL,
    mean            REAL NOT NULL DEFAULT 0,
    variance        REAL NOT NULL DEFAULT 0,
    samples         INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (device_id, metric)
);

CREATE TABLE IF NOT EXISTS device_policies (
    device_id       INTEGER PRIMARY KEY REFERENCES devices(id),
    internet_enabled INTEGER NOT NULL DEFAULT 1,
    block_start     TEXT,
    block_end       TEXT,
    blocked_domains TEXT,
    allowed_domains TEXT,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exposure_findings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER NOT NULL REFERENCES devices(id),
    finding_key     TEXT NOT NULL,
    severity        TEXT NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    recommendation  TEXT NOT NULL,
    evidence        TEXT,
    is_resolved     INTEGER NOT NULL DEFAULT 0,
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    UNIQUE(device_id, finding_key)
);

CREATE TABLE IF NOT EXISTS device_habits (
    device_id       INTEGER PRIMARY KEY REFERENCES devices(id),
    last_bucket     TEXT,               -- start of the last hour the habit model scored
    last_scored_at  TEXT,
    last_score      REAL,
    last_explanation TEXT
);

-- Group A: scores
-- When each device first used a website, so a site it still uses never looks "new"
-- after traffic_logs is trimmed. maintenance.cleanup_database forgets a name once the
-- lookup history no longer holds it, and "Delete history" empties the table.
CREATE TABLE IF NOT EXISTS seen_domains (
    device_id       INTEGER NOT NULL REFERENCES devices(id),
    domain          TEXT NOT NULL,
    first_seen      TEXT NOT NULL,
    PRIMARY KEY (device_id, domain)
);

-- Hours the habit model flagged; excluded from later training.
CREATE TABLE IF NOT EXISTS habit_flagged_hours (
    device_id       INTEGER NOT NULL REFERENCES devices(id),
    bucket_start    TEXT NOT NULL,
    PRIMARY KEY (device_id, bucket_start)
);
-- Group C: family
CREATE TABLE IF NOT EXISTS device_quarantine (
    device_id       INTEGER PRIMARY KEY REFERENCES devices(id),
    quarantined     INTEGER NOT NULL DEFAULT 1,
    quarantined_at  TEXT,
    guest_pass_until TEXT
);
-- End Group C: family

CREATE INDEX IF NOT EXISTS idx_events_device ON events(device_id);
CREATE INDEX IF NOT EXISTS idx_alerts_device ON alerts(device_id);
CREATE INDEX IF NOT EXISTS idx_traffic_device ON traffic_logs(device_id);
CREATE INDEX IF NOT EXISTS idx_trust_scores_device ON trust_scores(device_id);
CREATE INDEX IF NOT EXISTS idx_devices_type ON devices(device_type);
CREATE INDEX IF NOT EXISTS idx_devices_vendor ON devices(vendor);
CREATE INDEX IF NOT EXISTS idx_traffic_created ON traffic_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_traffic_domain ON traffic_logs(domain);
CREATE INDEX IF NOT EXISTS idx_traffic_blocked ON traffic_logs(was_blocked);
CREATE INDEX IF NOT EXISTS idx_alerts_resolved_created ON alerts(is_resolved, created_at);
CREATE INDEX IF NOT EXISTS idx_findings_device ON exposure_findings(device_id);
CREATE INDEX IF NOT EXISTS idx_findings_open ON exposure_findings(is_resolved, severity);

-- Group D: health
CREATE TABLE IF NOT EXISTS health_samples (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at      TEXT NOT NULL,
    gateway_ip      TEXT,
    gateway_ok      INTEGER,            -- 1 reachable, 0 not, NULL not checked
    gateway_ms      REAL,
    dns_ok          INTEGER,            -- 1 if at least one upstream answered
    dns_ms          REAL,               -- best upstream latency
    dns_detail      TEXT,               -- JSON: [{"upstream": "1.1.1.1", "ok": true, "ms": 12.3}]
    https_ok        INTEGER,            -- NULL when the probe is disabled
    https_ms        REAL
);
CREATE INDEX IF NOT EXISTS idx_health_samples_created ON health_samples(created_at);

CREATE TABLE IF NOT EXISTS health_outages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL DEFAULT 'outage',   -- outage | slowdown
    cause           TEXT NOT NULL,                    -- gateway | isp | dns | slow
    started_at      TEXT NOT NULL,
    ended_at        TEXT,
    detail          TEXT,
    alert_id        INTEGER
);
CREATE INDEX IF NOT EXISTS idx_health_outages_started ON health_outages(started_at);
-- Group B: protection (safesearch)
CREATE TABLE IF NOT EXISTS device_safesearch_overrides (
    device_id          INTEGER PRIMARY KEY REFERENCES devices(id),
    safesearch         INTEGER,   -- NULL = follow the household setting
    youtube_restricted TEXT       -- NULL = follow the household; off | moderate | strict
);
-- Group B: protection (B1 allowlists)
CREATE TABLE IF NOT EXISTS dns_allowlist (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    domain           TEXT NOT NULL,
    scope            TEXT NOT NULL CHECK (scope IN ('device', 'household')),
    device_id        INTEGER REFERENCES devices(id),
    expires_at       TEXT,
    threat_confirmed INTEGER NOT NULL DEFAULT 0,
    note             TEXT,
    created_at       TEXT NOT NULL,
    UNIQUE(domain, scope, device_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dns_allowlist_household
    ON dns_allowlist(domain) WHERE scope = 'household';
-- Group B: protection (categories)
CREATE TABLE IF NOT EXISTS device_category_overrides (
    device_id   INTEGER NOT NULL REFERENCES devices(id),
    category    TEXT NOT NULL,
    mode        TEXT NOT NULL CHECK (mode IN ('on', 'off')),  -- no row = follow the household
    PRIMARY KEY (device_id, category)
);

-- Group F: hardening
CREATE TABLE IF NOT EXISTS schema_version (
    version         INTEGER PRIMARY KEY,
    applied_at      TEXT NOT NULL,
    description     TEXT
);
-- One row: what Home Radar has done since the start (backend/db/lifetime.py). Counts
-- only, so they can outlive the pruned traffic_logs rows they came from.
CREATE TABLE IF NOT EXISTS lifetime_totals (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    threats             INTEGER NOT NULL DEFAULT 0,
    trackers            INTEGER NOT NULL DEFAULT 0,
    other_blocked       INTEGER NOT NULL DEFAULT 0,
    lookups             INTEGER NOT NULL DEFAULT 0,
    first_at            TEXT,                          -- first sign of Home Radar running
    counted_through_id  INTEGER NOT NULL DEFAULT 0,    -- last traffic_logs.id included above
    updated_at          TEXT
);
-- Additive indexes that keep retention pruning and paginated lists cheap.
CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at);
CREATE INDEX IF NOT EXISTS idx_trust_scores_device_created ON trust_scores(device_id, created_at);
CREATE INDEX IF NOT EXISTS idx_findings_resolved_seen ON exposure_findings(is_resolved, last_seen);

-- Group F: hardening (additive; CREATE IF NOT EXISTS runs on every init_db, so
-- existing databases pick these up on upgrade).
CREATE INDEX IF NOT EXISTS idx_traffic_device_created ON traffic_logs(device_id, created_at);
-- The covering index for the dashboard summary (idx_traffic_created_cover) is
-- created in init_db after the column upgrades: it includes block_category.
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at);
CREATE INDEX IF NOT EXISTS idx_events_device_created ON events(device_id, created_at);
