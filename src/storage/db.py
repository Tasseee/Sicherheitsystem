"""SQLite-Storage für kanonische Mini-SOC-Events und Findings."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from normalizer.schema import Event, Finding
from .models import PHASE9_SCHEMA_STATEMENTS, SCHEMA_STATEMENTS, WINDOWS_EVENTLOG_SCHEMA_STATEMENTS

logger = logging.getLogger(__name__)
DB_PATH = "data/soc.db"
DEFAULT_TIMEOUT_SECONDS = 15
MAX_QUERY_LIMIT = 10_000
SCHEMA_VERSION = 3
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


@contextmanager
def _get_conn() -> Iterator[sqlite3.Connection]:
    """Öffnet eine Verbindung mit aktivierten Foreign Keys."""
    db_path = Path(DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), timeout=DEFAULT_TIMEOUT_SECONDS)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {DEFAULT_TIMEOUT_SECONDS * 1000}")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
    finally:
        connection.close()


def _parse_aware(value: str, field_name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field_name} muss ein ISO-8601-Zeitstempel sein") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} benötigt einen Zeitzonenoffset")
    return parsed.astimezone(timezone.utc)


def _utc_iso(value: str, field_name: str) -> str:
    return _parse_aware(value, field_name).isoformat()


def _timestamp_us(value: str, field_name: str = "timestamp") -> int:
    delta = _parse_aware(value, field_name) - _EPOCH
    return ((delta.days * 86_400 + delta.seconds) * 1_000_000) + delta.microseconds


def _validate_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= MAX_QUERY_LIMIT:
        raise ValueError(f"limit muss zwischen 0 und {MAX_QUERY_LIMIT} liegen")
    return limit


def _migrate_v0_to_v1(connection: sqlite3.Connection) -> None:
    """Additive Phase-9-Migration; caller owns an IMMEDIATE transaction."""
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(events)").fetchall()
    }
    if "timestamp_us" not in columns:
        connection.execute("ALTER TABLE events ADD COLUMN timestamp_us INTEGER")

    rows = connection.execute("SELECT id, timestamp FROM events").fetchall()
    for row in rows:
        value = _timestamp_us(row["timestamp"], "events.timestamp")
        connection.execute(
            "UPDATE events SET timestamp_us = ? WHERE id = ?",
            (value, row["id"]),
        )

    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_events_timestamp_us ON events(timestamp_us, id)"
    )
    for statement in PHASE9_SCHEMA_STATEMENTS:
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 1")


def _migrate_v1_to_v2(connection: sqlite3.Connection) -> None:
    """Additive Windows Event Log cursor migration; caller owns an IMMEDIATE transaction."""
    for statement in WINDOWS_EVENTLOG_SCHEMA_STATEMENTS:
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 2")


def _migrate_v2_to_v3(connection: sqlite3.Connection) -> None:
    """Expand allowed Windows Event Log channels while preserving existing cursors.

    The old CHECK constraint cannot be altered in place in SQLite. Rebuild the
    small cursor table inside the caller-owned IMMEDIATE transaction.
    """
    connection.execute(
        "ALTER TABLE windows_eventlog_sources "
        "RENAME TO windows_eventlog_sources_v2"
    )
    connection.execute(WINDOWS_EVENTLOG_SCHEMA_STATEMENTS[0])
    connection.execute(
        """INSERT INTO windows_eventlog_sources
           (source_id, channel, generation_id, last_record_id, cursor_version,
            initialized, created_at, updated_at)
           SELECT source_id, channel, generation_id, last_record_id, cursor_version,
                  initialized, created_at, updated_at
           FROM windows_eventlog_sources_v2"""
    )
    connection.execute("DROP TABLE windows_eventlog_sources_v2")
    # The old index name remains occupied until the renamed table is dropped.
    connection.execute(WINDOWS_EVENTLOG_SCHEMA_STATEMENTS[1])
    connection.execute("PRAGMA user_version = 3")


def init_db() -> None:
    """Erstellt Basistabellen und migriert Schema-Versionen atomar bis zur aktuellen Version."""
    with _get_conn() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        with connection:
            for statement in SCHEMA_STATEMENTS:
                connection.execute(statement)

        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Datenbank-Schema {version} ist neuer als unterstützte Version {SCHEMA_VERSION}"
            )
        if version == 0:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                _migrate_v0_to_v1(connection)
            version = 1
        if version == 1:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                _migrate_v1_to_v2(connection)
            version = 2
        if version == 2:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                _migrate_v2_to_v3(connection)


def insert_event(event_dict: dict | Event) -> None:
    """Validiert und speichert ein Event; fehlende ID wird als UUIDv4 erzeugt."""
    data = event_dict.to_dict() if isinstance(event_dict, Event) else dict(event_dict)
    data.setdefault("id", str(uuid4()))
    data.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
    event = Event.from_dict(data)
    event.validate()
    timestamp = _utc_iso(event.timestamp, "timestamp")
    timestamp_us = _timestamp_us(timestamp)
    with _get_conn() as connection:
        with connection:
            connection.execute(
                "INSERT INTO events (id, timestamp, source, host, user, src_ip, action, raw, timestamp_us) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.id, timestamp, event.source, event.host, event.user,
                    event.src_ip, event.action, event.raw, timestamp_us,
                ),
            )


def insert_finding(finding_dict: dict | Finding) -> None:
    """Validiert und speichert ein Finding."""
    data = finding_dict.to_dict() if isinstance(finding_dict, Finding) else dict(finding_dict)
    finding = Finding(**data)
    finding.validate()
    detected_at = _utc_iso(finding.detected_at, "detected_at")
    with _get_conn() as connection:
        with connection:
            connection.execute(
                "INSERT INTO findings (rule_id, detected_at, severity, description, event_count) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    finding.rule_id, detected_at, finding.severity,
                    finding.description, finding.event_count,
                ),
            )


def get_recent_events(limit: int = 50) -> list[dict]:
    """Gibt die neuesten Events zurück; der öffentliche Event-Contract bleibt unverändert."""
    limit = _validate_limit(limit)
    with _get_conn() as connection:
        rows = connection.execute(
            "SELECT id, timestamp, source, host, user, src_ip, action, raw "
            "FROM events ORDER BY timestamp DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_recent_findings(limit: int = 20) -> list[dict]:
    """Gibt die neuesten Findings zurück (neueste zuerst)."""
    limit = _validate_limit(limit)
    with _get_conn() as connection:
        rows = connection.execute(
            "SELECT rule_id, detected_at, severity, description, event_count "
            "FROM findings ORDER BY detected_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
