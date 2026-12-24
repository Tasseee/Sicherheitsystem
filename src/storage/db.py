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
from .models import SCHEMA_STATEMENTS

logger = logging.getLogger(__name__)
DB_PATH = "data/soc.db"
DEFAULT_TIMEOUT_SECONDS = 15
MAX_QUERY_LIMIT = 10_000


@contextmanager
def _get_conn() -> Iterator[sqlite3.Connection]:
    """Öffnet eine Verbindung und schließt sie in jedem Fall wieder."""
    db_path = Path(DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), timeout=DEFAULT_TIMEOUT_SECONDS)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {DEFAULT_TIMEOUT_SECONDS * 1000}")
    try:
        yield connection
    finally:
        connection.close()


def _utc_iso(value: str, field_name: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field_name} muss ein ISO-8601-Zeitstempel sein") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} benötigt einen Zeitzonenoffset")
    return parsed.astimezone(timezone.utc).isoformat()


def _validate_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= MAX_QUERY_LIMIT:
        raise ValueError(f"limit muss zwischen 0 und {MAX_QUERY_LIMIT} liegen")
    return limit


def init_db() -> None:
    """Erstellt die Tabellen und aktiviert WAL für parallele Leser."""
    with _get_conn() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        with connection:
            for statement in SCHEMA_STATEMENTS:
                connection.execute(statement)


def insert_event(event_dict: dict | Event) -> None:
    """Validiert und speichert ein Event; fehlende ID wird als UUIDv4 erzeugt."""
    data = event_dict.to_dict() if isinstance(event_dict, Event) else dict(event_dict)
    data.setdefault("id", str(uuid4()))
    data.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
    event = Event.from_dict(data)
    event.validate()
    timestamp = _utc_iso(event.timestamp, "timestamp")
    with _get_conn() as connection:
        with connection:
            connection.execute(
                "INSERT INTO events (id, timestamp, source, host, user, src_ip, action, raw) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.id, timestamp, event.source, event.host, event.user,
                    event.src_ip, event.action, event.raw,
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
    """Gibt die neuesten Events zurück (neueste zuerst)."""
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
