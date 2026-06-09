import sqlite3
from pathlib import Path
from typing import Optional

SCHEMA_PATH = Path(__file__).parent / "schema.sql"
DEFAULT_DB_PATH = Path(__file__).parent.parent / "slipstream.db"

# Schema migrations — each runs exactly once, tracked by schema_version table.
# Add new entries here; never modify existing ones.
MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "Add energy_score and estimated_minutes to tasks",
        "ALTER TABLE tasks ADD COLUMN energy_score INTEGER;\n"
        "ALTER TABLE tasks ADD COLUMN estimated_minutes INTEGER;",
    ),
    (
        2,
        "Add url to tasks",
        "ALTER TABLE tasks ADD COLUMN url TEXT;",
    ),
    (
        3,
        "Add stage to habits (developing/maintaining)",
        "ALTER TABLE habits ADD COLUMN stage TEXT NOT NULL DEFAULT 'developing';",
    ),
    (
        4,
        "Add consecutive_windows to habits",
        "ALTER TABLE habits ADD COLUMN consecutive_windows INTEGER NOT NULL DEFAULT 0;",
    ),
    (
        5,
        "Add promoted_at to habits",
        "ALTER TABLE habits ADD COLUMN promoted_at TEXT;",
    ),
    (
        6,
        "Add daily_stats table for energy tracking",
        "CREATE TABLE IF NOT EXISTS daily_stats (date TEXT PRIMARY KEY, energy_completed INTEGER NOT NULL DEFAULT 0);",
    ),
    (
        7,
        "Add energy_score to habits",
        "ALTER TABLE habits ADD COLUMN energy_score INTEGER NOT NULL DEFAULT 3;",
    ),
]


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or DEFAULT_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize the database. Idempotent — safe to call multiple times."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text())
        for version, _desc, sql in MIGRATIONS:
            exists = conn.execute(
                "SELECT 1 FROM schema_version WHERE version = ?", (version,)
            ).fetchone()
            if not exists:
                conn.executescript(sql)
                conn.execute(
                    "INSERT INTO schema_version (version) VALUES (?)", (version,)
                )
                conn.commit()
    finally:
        conn.close()


def seed_test_data(db_path: Optional[Path] = None) -> None:
    """Insert a handful of sample tasks for development smoke testing."""
    from datetime import datetime, timedelta
    from db.queries import create_task
    from db.models import Task

    conn = get_connection(db_path)
    try:
        existing = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        if existing > 0:
            return
        now = datetime.now()
        samples = [
            Task(title="Call immunologist", source="telegram",
                 constraints={"type": "business_hours", "note": "Mon–Fri 9am–5pm"},
                 priority_score=0.8),
            Task(title="Buy mattress protector", source="telegram",
                 priority_score=0.4),
            Task(title="Review PR #42", source="telegram",
                 due_date=now + timedelta(days=1), priority_score=0.9),
            Task(title="Pick up film from lab", source="telegram",
                 priority_score=0.5),
            Task(title="Pay Mastercard", source="telegram",
                 due_date=now + timedelta(days=5), priority_score=0.7),
        ]
        for task in samples:
            create_task(conn, task)
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    seed_test_data()
    print(f"Database ready at {DEFAULT_DB_PATH}")
