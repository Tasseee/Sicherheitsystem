"""SQLite-Tabellendefinitionen für Mini-SOC."""

SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS events (
        id TEXT PRIMARY KEY,
        timestamp TEXT NOT NULL,
        source TEXT NOT NULL,
        host TEXT NOT NULL,
        user TEXT NULL,
        src_ip TEXT NULL,
        action TEXT NOT NULL,
        raw TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS findings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rule_id TEXT NOT NULL,
        detected_at TEXT NOT NULL,
        severity TEXT NOT NULL,
        description TEXT NOT NULL,
        event_count INTEGER NOT NULL CHECK (event_count >= 1)
    )""",
)
