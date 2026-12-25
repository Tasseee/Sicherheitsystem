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

PHASE9_SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS log_sources (
        source_id TEXT PRIMARY KEY,
        configured_path TEXT NOT NULL,
        rotation_candidates TEXT NOT NULL DEFAULT '[]',
        active_generation_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS log_source_generations (
        generation_id TEXT PRIMARY KEY,
        source_id TEXT NOT NULL REFERENCES log_sources(source_id) ON DELETE RESTRICT,
        file_identity TEXT NOT NULL,
        identity_reliable INTEGER NOT NULL CHECK (identity_reliable IN (0, 1)),
        original_path TEXT NOT NULL,
        last_known_path TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active', 'draining', 'closed', 'lost')),
        byte_offset INTEGER NOT NULL DEFAULT 0 CHECK (byte_offset >= 0),
        cursor_version INTEGER NOT NULL DEFAULT 0 CHECK (cursor_version >= 0),
        discard_start_offset INTEGER,
        discard_active INTEGER NOT NULL DEFAULT 0 CHECK (discard_active IN (0, 1)),
        checkpoint_start_offset INTEGER,
        checkpoint_end_offset INTEGER,
        checkpoint_hash TEXT,
        opened_at TEXT NOT NULL,
        closed_at TEXT,
        close_reason TEXT,
        final_byte_offset INTEGER,
        UNIQUE (source_id, generation_id),
        CHECK (
            (discard_active = 0 AND discard_start_offset IS NULL)
            OR (discard_active = 1 AND discard_start_offset IS NOT NULL AND discard_start_offset >= 0)
        ),
        CHECK (
            (checkpoint_start_offset IS NULL AND checkpoint_end_offset IS NULL AND checkpoint_hash IS NULL)
            OR (
                checkpoint_start_offset IS NOT NULL
                AND checkpoint_end_offset IS NOT NULL
                AND checkpoint_hash IS NOT NULL
                AND checkpoint_start_offset >= 0
                AND checkpoint_end_offset > checkpoint_start_offset
            )
        )
    )""",
    """CREATE TABLE IF NOT EXISTS event_sources (
        event_id TEXT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
        source_id TEXT NOT NULL,
        generation_id TEXT NOT NULL,
        start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
        end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
        line_hash TEXT NOT NULL,
        ingested_at TEXT NOT NULL,
        UNIQUE (generation_id, start_offset),
        FOREIGN KEY (source_id, generation_id)
            REFERENCES log_source_generations(source_id, generation_id)
            ON DELETE RESTRICT
    )""",
    """CREATE INDEX IF NOT EXISTS idx_event_sources_source_generation
        ON event_sources(source_id, generation_id, start_offset)""",
    """CREATE TABLE IF NOT EXISTS ingestion_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id TEXT NOT NULL REFERENCES log_sources(source_id) ON DELETE RESTRICT,
        generation_id TEXT REFERENCES log_source_generations(generation_id) ON DELETE RESTRICT,
        event_type TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        start_offset INTEGER,
        end_offset INTEGER,
        details_json TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE INDEX IF NOT EXISTS idx_ingestion_audit_source_time
        ON ingestion_audit(source_id, occurred_at DESC)""",
    """CREATE TABLE IF NOT EXISTS finding_occurrences (
        occurrence_key TEXT PRIMARY KEY,
        finding_id INTEGER NOT NULL REFERENCES findings(id) ON DELETE RESTRICT,
        rule_id TEXT NOT NULL,
        trigger_event_id TEXT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
        evidence_fingerprint TEXT NOT NULL,
        first_detected_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS finding_events (
        occurrence_key TEXT NOT NULL REFERENCES finding_occurrences(occurrence_key) ON DELETE CASCADE,
        event_id TEXT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
        PRIMARY KEY (occurrence_key, event_id)
    )""",
    """CREATE INDEX IF NOT EXISTS idx_finding_events_event
        ON finding_events(event_id)""",
)


WINDOWS_EVENTLOG_SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS windows_eventlog_sources (
        source_id TEXT PRIMARY KEY,
        channel TEXT NOT NULL CHECK (channel IN (
            'Security', 'System',
            'Microsoft-Windows-PowerShell/Operational',
            'PowerShellCore/Operational'
        )),
        generation_id TEXT NOT NULL,
        last_record_id INTEGER NOT NULL DEFAULT 0 CHECK (last_record_id >= 0),
        cursor_version INTEGER NOT NULL DEFAULT 0 CHECK (cursor_version >= 0),
        initialized INTEGER NOT NULL DEFAULT 0 CHECK (initialized IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS idx_windows_eventlog_channel
        ON windows_eventlog_sources(channel, updated_at DESC)""",
)
