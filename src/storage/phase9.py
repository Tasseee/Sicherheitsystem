"""Atomic SQLite operations for persistent log ingestion (Phase 9)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import uuid4

from normalizer.schema import Event
from . import db


class CursorConflict(RuntimeError):
    """The cursor changed since the caller read it."""


class IngestionIntegrityError(RuntimeError):
    """A source position or event ID conflicts with persisted data."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode_source(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    data["rotation_candidates"] = json.loads(data["rotation_candidates"])
    return data


def _decode_generation(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    data["file_identity"] = json.loads(data["file_identity"])
    return data


def register_log_source(
    source_id: str, configured_path: str, rotation_candidates: Iterable[str]
) -> dict[str, Any]:
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 256:
        raise ValueError("source_id must be a non-empty string of at most 256 characters")
    if not isinstance(configured_path, str) or not configured_path.strip():
        raise ValueError("configured_path must be non-empty")
    candidates = list(rotation_candidates)
    if any(not isinstance(item, str) or not item.strip() for item in candidates):
        raise ValueError("rotation candidate paths must be non-empty strings")
    if len(set(candidates)) != len(candidates):
        raise ValueError("rotation candidate paths must be unique")
    now = _now()
    with db._get_conn() as connection:
        with connection:
            connection.execute(
                """INSERT INTO log_sources
                   (source_id, configured_path, rotation_candidates, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(source_id) DO UPDATE SET
                     configured_path=excluded.configured_path,
                     rotation_candidates=excluded.rotation_candidates,
                     updated_at=excluded.updated_at""",
                (
                    source_id, configured_path,
                    json.dumps(candidates, ensure_ascii=False, separators=(",", ":")),
                    now, now,
                ),
            )
        row = connection.execute(
            "SELECT * FROM log_sources WHERE source_id = ?", (source_id,)
        ).fetchone()
    result = _decode_source(row)
    assert result is not None
    return result


def get_log_source(source_id: str) -> dict[str, Any] | None:
    with db._get_conn() as connection:
        row = connection.execute(
            "SELECT * FROM log_sources WHERE source_id = ?", (source_id,)
        ).fetchone()
    return _decode_source(row)


def create_generation(
    source_id: str,
    file_identity: Mapping[str, Any],
    identity_reliable: bool,
    path: str,
    *,
    status: str = "active",
) -> dict[str, Any]:
    if status not in {"active", "draining", "closed", "lost"}:
        raise ValueError("invalid generation status")
    if not isinstance(path, str) or not path:
        raise ValueError("path must be non-empty")
    generation_id = str(uuid4())
    now = _now()
    identity_json = json.dumps(
        dict(file_identity), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    with db._get_conn() as connection:
        with connection:
            if connection.execute(
                "SELECT 1 FROM log_sources WHERE source_id = ?", (source_id,)
            ).fetchone() is None:
                raise ValueError(f"unknown source_id: {source_id}")
            connection.execute(
                """INSERT INTO log_source_generations
                   (generation_id, source_id, file_identity, identity_reliable,
                    original_path, last_known_path, status, opened_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    generation_id, source_id, identity_json, int(bool(identity_reliable)),
                    path, path, status, now,
                ),
            )
            if status == "active":
                connection.execute(
                    "UPDATE log_sources SET active_generation_id=?, updated_at=? WHERE source_id=?",
                    (generation_id, now, source_id),
                )
        row = connection.execute(
            "SELECT * FROM log_source_generations WHERE generation_id=?",
            (generation_id,),
        ).fetchone()
    result = _decode_generation(row)
    assert result is not None
    return result


def get_generation(generation_id: str) -> dict[str, Any] | None:
    with db._get_conn() as connection:
        row = connection.execute(
            "SELECT * FROM log_source_generations WHERE generation_id=?",
            (generation_id,),
        ).fetchone()
    return _decode_generation(row)


def list_generations(
    source_id: str, statuses: Iterable[str] | None = None
) -> list[dict[str, Any]]:
    values = list(statuses or [])
    allowed = {"active", "draining", "closed", "lost"}
    if any(value not in allowed for value in values):
        raise ValueError("invalid generation status filter")
    with db._get_conn() as connection:
        if values:
            marks = ",".join("?" for _ in values)
            rows = connection.execute(
                f"SELECT * FROM log_source_generations WHERE source_id=? "
                f"AND status IN ({marks}) ORDER BY opened_at, generation_id",
                (source_id, *values),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM log_source_generations WHERE source_id=? "
                "ORDER BY opened_at, generation_id",
                (source_id,),
            ).fetchall()
    return [_decode_generation(row) for row in rows]  # type: ignore[misc]


def update_generation_path(generation_id: str, path: str) -> None:
    if not path:
        raise ValueError("path must be non-empty")
    with db._get_conn() as connection:
        with connection:
            cursor = connection.execute(
                "UPDATE log_source_generations SET last_known_path=? WHERE generation_id=?",
                (path, generation_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(generation_id)


def set_generation_status(
    generation_id: str,
    status: str,
    *,
    reason: str | None = None,
    final_byte_offset: int | None = None,
) -> None:
    if status not in {"active", "draining", "closed", "lost"}:
        raise ValueError("invalid generation status")
    terminal = status in {"closed", "lost"}
    now = _now() if terminal else None
    with db._get_conn() as connection:
        with connection:
            row = connection.execute(
                "SELECT source_id, byte_offset FROM log_source_generations WHERE generation_id=?",
                (generation_id,),
            ).fetchone()
            if row is None:
                raise KeyError(generation_id)
            final_value = final_byte_offset
            if terminal and final_value is None:
                final_value = int(row["byte_offset"])
            connection.execute(
                """UPDATE log_source_generations
                   SET status=?, closed_at=?, close_reason=?, final_byte_offset=?
                   WHERE generation_id=?""",
                (status, now, reason, final_value if terminal else None, generation_id),
            )
            if status != "active":
                connection.execute(
                    """UPDATE log_sources SET active_generation_id=NULL, updated_at=?
                       WHERE source_id=? AND active_generation_id=?""",
                    (_now(), row["source_id"], generation_id),
                )
            else:
                connection.execute(
                    "UPDATE log_sources SET active_generation_id=?, updated_at=? WHERE source_id=?",
                    (generation_id, _now(), row["source_id"]),
                )


def add_audit_entry(
    source_id: str,
    event_type: str,
    *,
    generation_id: str | None = None,
    start_offset: int | None = None,
    end_offset: int | None = None,
    details: Mapping[str, Any] | None = None,
) -> None:
    if not event_type:
        raise ValueError("event_type must be non-empty")
    encoded = json.dumps(dict(details or {}), ensure_ascii=False, sort_keys=True)
    with db._get_conn() as connection:
        with connection:
            connection.execute(
                """INSERT INTO ingestion_audit
                   (source_id, generation_id, event_type, occurred_at,
                    start_offset, end_offset, details_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (source_id, generation_id, event_type, _now(),
                 start_offset, end_offset, encoded),
            )


def commit_ingestion_batch(
    *,
    source_id: str,
    generation_id: str,
    expected_cursor_version: int,
    expected_byte_offset: int,
    new_byte_offset: int,
    records: Iterable[Mapping[str, Any]],
    discard_active: bool = False,
    discard_start_offset: int | None = None,
    checkpoint_start_offset: int | None = None,
    checkpoint_end_offset: int | None = None,
    checkpoint_hash: str | None = None,
    audit_entries: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Atomically persist Events, source links, audit, cursor and discard state.

    Replaying an existing source position with the same line hash reuses its
    stored event ID. A changed hash or a cursor CAS loss rolls the whole batch back.
    """
    for name, value in (
        ("expected_cursor_version", expected_cursor_version),
        ("expected_byte_offset", expected_byte_offset),
        ("new_byte_offset", new_byte_offset),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if new_byte_offset < expected_byte_offset:
        raise ValueError("new_byte_offset cannot move backwards")
    if discard_active != (discard_start_offset is not None):
        raise ValueError("discard_active and discard_start_offset must be set together")
    if checkpoint_hash is not None and (
        len(checkpoint_hash) != 64 or any(c not in "0123456789abcdef" for c in checkpoint_hash)
    ):
        raise ValueError("checkpoint_hash must be a lowercase SHA-256 digest")
    checkpoints = (checkpoint_start_offset, checkpoint_end_offset, checkpoint_hash)
    if any(value is not None for value in checkpoints):
        if any(value is None for value in checkpoints):
            raise ValueError("checkpoint offsets and hash must be supplied together")
        if checkpoint_start_offset < 0 or checkpoint_end_offset <= checkpoint_start_offset:
            raise ValueError("invalid checkpoint byte range")
        if checkpoint_end_offset > new_byte_offset:
            raise ValueError("checkpoint cannot be beyond the new cursor")

    prepared: list[dict[str, Any]] = []
    previous_end = expected_byte_offset
    for item in records:
        try:
            start, end = item["start_offset"], item["end_offset"]
            line_hash, event_data = item["line_hash"], item["event"]
        except KeyError as exc:
            raise ValueError(f"missing ingestion field: {exc.args[0]}") from exc
        if (
            isinstance(start, bool) or not isinstance(start, int) or start < previous_end
            or isinstance(end, bool) or not isinstance(end, int) or end <= start
            or end > new_byte_offset
        ):
            raise ValueError("invalid or overlapping source byte ranges")
        if (
            not isinstance(line_hash, str) or len(line_hash) != 64
            or any(c not in "0123456789abcdef" for c in line_hash)
        ):
            raise ValueError("line_hash must be a lowercase SHA-256 digest")
        event = Event.from_dict(dict(event_data)) if isinstance(event_data, Mapping) else event_data
        if not isinstance(event, Event):
            raise TypeError("event must be Event or an Event mapping")
        event.validate()
        timestamp = db._utc_iso(event.timestamp, "timestamp")
        prepared.append({
            "start": start, "end": end, "hash": line_hash, "event": event,
            "timestamp": timestamp, "timestamp_us": db._timestamp_us(timestamp),
        })
        previous_end = end

    audits: list[dict[str, Any]] = []
    for item in audit_entries:
        event_type = item.get("event_type")
        if not isinstance(event_type, str) or not event_type:
            raise ValueError("audit event_type must be non-empty")
        audits.append({
            "event_type": event_type,
            "start": item.get("start_offset"),
            "end": item.get("end_offset"),
            "details": json.dumps(dict(item.get("details") or {}), ensure_ascii=False, sort_keys=True),
        })

    ids: list[str] = []
    inserted = reused = 0
    now = _now()
    with db._get_conn() as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            generation = connection.execute(
                """SELECT source_id, status, byte_offset, cursor_version
                   FROM log_source_generations WHERE generation_id=?""",
                (generation_id,),
            ).fetchone()
            if generation is None or generation["source_id"] != source_id:
                raise KeyError(generation_id)
            if generation["status"] not in {"active", "draining"}:
                raise IngestionIntegrityError("generation is not ingestible")
            if (
                generation["cursor_version"] != expected_cursor_version
                or generation["byte_offset"] != expected_byte_offset
            ):
                raise CursorConflict("cursor version or byte offset changed")

            for item in prepared:
                existing = connection.execute(
                    """SELECT event_id, line_hash FROM event_sources
                       WHERE generation_id=? AND start_offset=?""",
                    (generation_id, item["start"]),
                ).fetchone()
                if existing is not None:
                    if existing["line_hash"] != item["hash"]:
                        raise IngestionIntegrityError("source position has a different line hash")
                    ids.append(existing["event_id"])
                    reused += 1
                    continue

                event: Event = item["event"]
                duplicate_id = connection.execute(
                    "SELECT 1 FROM events WHERE id=?", (event.id,)
                ).fetchone()
                if duplicate_id is not None:
                    raise IngestionIntegrityError("event ID already exists at another source position")
                connection.execute(
                    """INSERT INTO events
                       (id, timestamp, source, host, user, src_ip, action, raw, timestamp_us)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (event.id, item["timestamp"], event.source, event.host,
                     event.user, event.src_ip, event.action, event.raw, item["timestamp_us"]),
                )
                connection.execute(
                    """INSERT INTO event_sources
                       (event_id, source_id, generation_id, start_offset,
                        end_offset, line_hash, ingested_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (event.id, source_id, generation_id, item["start"],
                     item["end"], item["hash"], now),
                )
                ids.append(event.id)
                inserted += 1

            for audit in audits:
                connection.execute(
                    """INSERT INTO ingestion_audit
                       (source_id, generation_id, event_type, occurred_at,
                        start_offset, end_offset, details_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (source_id, generation_id, audit["event_type"], now,
                     audit["start"], audit["end"], audit["details"]),
                )

            cursor = connection.execute(
                """UPDATE log_source_generations
                   SET byte_offset=?, cursor_version=cursor_version+1,
                       discard_active=?, discard_start_offset=?,
                       checkpoint_start_offset=?, checkpoint_end_offset=?, checkpoint_hash=?
                   WHERE generation_id=? AND source_id=? AND cursor_version=? AND byte_offset=?
                     AND status IN ('active', 'draining')""",
                (new_byte_offset, int(discard_active), discard_start_offset,
                 checkpoint_start_offset, checkpoint_end_offset, checkpoint_hash,
                 generation_id, source_id, expected_cursor_version, expected_byte_offset),
            )
            if cursor.rowcount != 1:
                raise CursorConflict("cursor CAS failed")
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

    return {
        "event_ids": tuple(ids),
        "inserted": inserted,
        "reused": reused,
        "new_byte_offset": new_byte_offset,
        "new_cursor_version": expected_cursor_version + 1,
    }


def get_event_source(generation_id: str, start_offset: int) -> dict[str, Any] | None:
    with db._get_conn() as connection:
        row = connection.execute(
            "SELECT * FROM event_sources WHERE generation_id=? AND start_offset=?",
            (generation_id, start_offset),
        ).fetchone()
    return dict(row) if row is not None else None


def get_audit_entries(source_id: str) -> list[dict[str, Any]]:
    with db._get_conn() as connection:
        rows = connection.execute(
            "SELECT * FROM ingestion_audit WHERE source_id=? ORDER BY id",
            (source_id,),
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item.pop("details_json"))
        results.append(item)
    return results


def get_log_sources() -> list[dict[str, Any]]:
    """Return all configured sources in stable source_id order."""
    with db._get_conn() as connection:
        rows = connection.execute(
            "SELECT * FROM log_sources ORDER BY source_id"
        ).fetchall()
    return [_decode_source(row) for row in rows]  # type: ignore[misc]


def get_recent_audit_entries(limit: int = 50) -> list[dict[str, Any]]:
    """Return a bounded newest-first view of collector and correlation activity."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    with db._get_conn() as connection:
        rows = connection.execute(
            """SELECT * FROM ingestion_audit
               ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item.pop("details_json"))
        result.append(item)
    return result
