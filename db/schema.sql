-- schema_version: tracks applied migrations
CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tasks (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'inbox',
    print_type      TEXT,
    parent_id       TEXT REFERENCES tasks(id),
    source          TEXT NOT NULL DEFAULT 'telegram',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    due_date        TEXT,
    last_printed    TEXT,
    carryover_count INTEGER NOT NULL DEFAULT 0,
    constraints     TEXT,
    priority_score  REAL
);

CREATE TABLE IF NOT EXISTS habits (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    prints_as       TEXT NOT NULL,
    quota           INTEGER NOT NULL,
    window          TEXT NOT NULL,
    preferred_days  TEXT NOT NULL DEFAULT '[]',
    rest_days       TEXT NOT NULL DEFAULT '[]',
    nudge_threshold REAL NOT NULL DEFAULT 0.5,
    show_progress   INTEGER NOT NULL DEFAULT 1,
    notes           TEXT,
    active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS habit_completions (
    id              TEXT PRIMARY KEY,
    habit_id        TEXT NOT NULL REFERENCES habits(id),
    completed_at    TEXT NOT NULL,
    window_start    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS habit_stacks (
    id              TEXT PRIMARY KEY,
    anchor_type     TEXT NOT NULL,
    anchor_id       TEXT NOT NULL,
    steps           TEXT NOT NULL DEFAULT '[]',
    active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS recurring (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    prints_as       TEXT NOT NULL,
    due_date        TEXT NOT NULL,
    recurrence      TEXT NOT NULL,
    advance_days    INTEGER NOT NULL DEFAULT 7,
    priority        TEXT NOT NULL DEFAULT 'medium',
    constraints     TEXT,
    last_completed  TEXT,
    active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS print_log (
    id              TEXT PRIMARY KEY,
    task_id         TEXT,
    printed_at      TEXT NOT NULL,
    slip_text       TEXT NOT NULL,
    print_type      TEXT NOT NULL,
    outcome         TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS shopping_items (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    added_at        TEXT NOT NULL DEFAULT (datetime('now')),
    purchased_at    TEXT
);

CREATE TABLE IF NOT EXISTS daily_stats (
    date            TEXT PRIMARY KEY,
    energy_completed INTEGER NOT NULL DEFAULT 0
);
