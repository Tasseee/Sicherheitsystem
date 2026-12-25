"""Transactional persistence for Windows Event Log cursors and normalized events."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Iterable
from uuid import uuid4

from normalizer.schema import Event
from storage import db

ALLOWED_CHANNELS = {
    "Security", "System",
    "Microsoft-Windows-PowerShell/Operational",
    "PowerShellCore/Operational",
}


class WindowsCursorConflict(RuntimeError):
    """Another Windows Event Log worker committed the source cursor first."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    data["initialized"] = bool(data["initialized"])
    return data


def register_source(source_id: str, channel: str) -> dict:
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 256:
        raise ValueError("source_id must be a non-empty string of at most 256 characters")
    if channel not in ALLOWED_CHANNELS:
        raise ValueError(f"unsupported Windows Event Log channel: {channel!r}")
    now = _now()
    with db._get_conn() as connection:
        with connection:
            connection.execute(
                """INSERT OR IGNORE INTO windows_eventlog_sources
                   (source_id, channel, generation_id, last_record_id, cursor_version,
                    initialized, created_at, updated_at)
                   VALUES (?, ?, ?, 0, 0, 0, ?, ?)""",
                (source_id, channel, str(uuid4()), now, now),
            )
        row = connection.execute(
            "SELECT * FROM windows_eventlog_sources WHERE source_id=?",
            (source_id,),
        ).fetchone()
    result = _decode(row)
    assert result is not None
    if result["channel"] != channel:
        raise ValueError(
            f"source_id {source_id!r} is already registered for channel {result['channel']!r}"
        )
    return result


def get_source(source_id: str) -> dict | None:
    with db._get_conn() as connection:
        row = connection.execute(
            "SELECT * FROM windows_eventlog_sources WHERE source_id=?",
            (source_id,),
        ).fetchone()
    return _decode(row)


def reset_generation(
    source_id: str,
    *,
    expected_generation_id: str,
    expected_cursor_version: int,
) -> dict:
    """Start a new record-ID generation after an observable log clear/reset."""
    new_generation = str(uuid4())
    now = _now()
    with db._get_conn() as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """UPDATE windows_eventlog_sources
                   SET generation_id=?, last_record_id=0, cursor_version=cursor_version+1,
                       initialized=0, updated_at=?
                   WHERE source_id=? AND generation_id=? AND cursor_version=?""",
                (
                    new_generation, now, source_id,
                    expected_generation_id, expected_cursor_version,
                ),
            )
            if cursor.rowcount != 1:
                raise WindowsCursorConflict(
                    f"Windows Event Log cursor changed for source {source_id!r}"
                )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
    result = get_source(source_id)
    if result is None:
        raise KeyError(source_id)
    return result


def commit_batch(
    source_id: str,
    *,
    expected_generation_id: str,
    expected_cursor_version: int,
    expected_last_record_id: int,
    records: Iterable[tuple[int, Event | None]],
    new_last_record_id: int,
    initialized: bool = True,
) -> dict:
    """Atomically persist normalized events and advance the EventRecordID cursor.

    Every XML record advances the cursor, including event IDs which are not yet
    mapped into the shared Event contract. The CAS and event inserts share one
    IMMEDIATE transaction, so replay after a crash cannot partially advance it.
    """
    if isinstance(new_last_record_id, bool) or not isinstance(new_last_record_id, int):
        raise ValueError("new_last_record_id must be an integer")
    if new_last_record_id < expected_last_record_id:
        raise ValueError("Windows Event Log cursor cannot move backwards")
    if not isinstance(initialized, bool):
        raise ValueError("initialized must be a boolean")

    prepared: list[tuple[int, Event | None, str | None, int | None]] = []
    previous_record_id = expected_last_record_id
    for record_id, event in records:
        if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id < 1:
            raise ValueError("record_id must be a positive integer")
        if record_id <= previous_record_id:
            raise ValueError("record IDs must be strictly increasing and greater than the cursor")
        previous_record_id = record_id
        if event is None:
            prepared.append((record_id, None, None, None))
            continue
        if not isinstance(event, Event):
            raise TypeError("record event must be Event or None")
        event.validate()
        timestamp = db._utc_iso(event.timestamp, "timestamp")
        prepared.append((
            record_id, event, timestamp, db._timestamp_us(timestamp, "timestamp")
        ))

    if prepared and previous_record_id != new_last_record_id:
        raise ValueError("new_last_record_id must equal the final record in the batch")
    if not prepared and new_last_record_id != expected_last_record_id:
        raise ValueError("cursor may only advance when records are supplied")

    inserted = 0
    now = _now()
    with db._get_conn() as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT generation_id, cursor_version, last_record_id
                   FROM windows_eventlog_sources WHERE source_id=?""",
                (source_id,),
            ).fetchone()
            if row is None:
                raise KeyError(source_id)
            if (
                row["generation_id"] != expected_generation_id
                or int(row["cursor_version"]) != expected_cursor_version
                or int(row["last_record_id"]) != expected_last_record_id
            ):
                raise WindowsCursorConflict(
                    f"Windows Event Log cursor changed for source {source_id!r}"
                )

            for _record_id, event, timestamp, timestamp_us in prepared:
                if event is None:
                    continue
                connection.execute(
                    """INSERT INTO events
                       (id, timestamp, source, host, user, src_ip, action, raw, timestamp_us)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        event.id, timestamp, event.source, event.host, event.user,
                        event.src_ip, event.action, event.raw, timestamp_us,
                    ),
                )
                inserted += 1

            cursor = connection.execute(
                """UPDATE windows_eventlog_sources
                   SET last_record_id=?, cursor_version=cursor_version+1,
                       initialized=?, updated_at=?
                   WHERE source_id=? AND generation_id=? AND cursor_version=?""",
                (
                    new_last_record_id, int(initialized), now, source_id,
                    expected_generation_id, expected_cursor_version,
                ),
            )
            if cursor.rowcount != 1:
                raise WindowsCursorConflict(
                    f"Windows Event Log cursor changed for source {source_id!r}"
                )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

    current = get_source(source_id)
    assert current is not None
    return {
        "events_inserted": inserted,
        "records_processed": len(prepared),
        "last_record_id": current["last_record_id"],
        "cursor_version": current["cursor_version"],
        "generation_id": current["generation_id"],
    }


def get_sources() -> list[dict]:
    """Return all registered Windows channel cursors for local status display."""
    with db._get_conn() as connection:
        rows = connection.execute(
            """SELECT source_id, channel, generation_id, last_record_id,
                      cursor_version, initialized, created_at, updated_at
               FROM windows_eventlog_sources
               ORDER BY channel, source_id"""
        ).fetchall()
    return [_decode(row) for row in rows]  # type: ignore[misc]
