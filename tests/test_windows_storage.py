"""Tests for transactional Windows Event Log cursor persistence."""
from __future__ import annotations

import sqlite3
from uuid import uuid4

import pytest

from normalizer.schema import Event
from storage import db
from storage.windows_eventlog import (
    WindowsCursorConflict,
    commit_batch,
    get_source,
    register_source,
    reset_generation,
)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "soc.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    return path


def _event(record_id: int) -> Event:
    return Event(
        id=str(uuid4()),
        timestamp="2026-12-25T10:00:00+00:00",
        source="windows_security",
        host="pc.example",
        action="login_failed",
        raw=f"<EventRecordID>{record_id}</EventRecordID>",
        user="alice",
        src_ip="203.0.113.5",
    )


def test_migration_creates_windows_eventlog_cursor_schema(tmp_db):
    with sqlite3.connect(tmp_db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        names = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert "windows_eventlog_sources" in names


def test_register_source_is_idempotent_and_channel_is_immutable(tmp_db):
    first = register_source("security-main", "Security")
    second = register_source("security-main", "Security")
    assert first["generation_id"] == second["generation_id"]
    assert second["last_record_id"] == 0
    assert second["initialized"] is False
    with pytest.raises(ValueError, match="already registered"):
        register_source("security-main", "System")


def test_commit_batch_inserts_supported_events_and_advances_full_record_cursor(tmp_db):
    state = register_source("security-main", "Security")
    result = commit_batch(
        "security-main",
        expected_generation_id=state["generation_id"],
        expected_cursor_version=state["cursor_version"],
        expected_last_record_id=state["last_record_id"],
        records=[(10, _event(10)), (11, None), (12, _event(12))],
        new_last_record_id=12,
    )
    current = get_source("security-main")
    assert result["events_inserted"] == 2
    assert result["records_processed"] == 3
    assert current["last_record_id"] == 12
    assert current["cursor_version"] == 1
    assert current["initialized"] is True
    assert len(db.get_recent_events(10)) == 2


def test_stale_windows_worker_loses_cursor_cas_without_duplicate_event(tmp_db):
    state = register_source("security-main", "Security")
    event = _event(7)
    kwargs = {
        "expected_generation_id": state["generation_id"],
        "expected_cursor_version": state["cursor_version"],
        "expected_last_record_id": state["last_record_id"],
        "records": [(7, event)],
        "new_last_record_id": 7,
    }
    commit_batch("security-main", **kwargs)
    with pytest.raises(WindowsCursorConflict):
        commit_batch("security-main", **kwargs)
    assert len(db.get_recent_events(10)) == 1


def test_reset_generation_uses_cas_and_resets_record_id(tmp_db):
    state = register_source("security-main", "Security")
    commit_batch(
        "security-main",
        expected_generation_id=state["generation_id"],
        expected_cursor_version=state["cursor_version"],
        expected_last_record_id=0,
        records=[(99, _event(99))],
        new_last_record_id=99,
    )
    before = get_source("security-main")
    reset = reset_generation(
        "security-main",
        expected_generation_id=before["generation_id"],
        expected_cursor_version=before["cursor_version"],
    )
    assert reset["generation_id"] != before["generation_id"]
    assert reset["last_record_id"] == 0
    assert reset["cursor_version"] == before["cursor_version"] + 1
    assert reset["initialized"] is False
    assert len(db.get_recent_events(10)) == 1


def test_bad_event_does_not_advance_cursor_or_insert_events(tmp_db):
    state = register_source("security-main", "Security")
    bad = Event(
        id="not-a-uuid",
        timestamp="2026-12-25T10:00:00+00:00",
        source="windows_security",
        host="pc",
        action="login_failed",
        raw="bad",
    )
    with pytest.raises(ValueError):
        commit_batch(
            "security-main",
            expected_generation_id=state["generation_id"],
            expected_cursor_version=state["cursor_version"],
            expected_last_record_id=0,
            records=[(1, _event(1)), (2, bad)],
            new_last_record_id=2,
        )
    current = get_source("security-main")
    assert current["last_record_id"] == 0
    assert db.get_recent_events(10) == []



def test_v2_migration_preserves_existing_cursors_and_allows_powershell(tmp_db):
    # Start with a real cursor, then reconstruct the previous v2 CHECK constraint.
    original = register_source("security-main", "Security")
    committed = commit_batch(
        "security-main",
        expected_generation_id=original["generation_id"],
        expected_cursor_version=original["cursor_version"],
        expected_last_record_id=original["last_record_id"],
        records=[(42, None)],
        new_last_record_id=42,
    )
    with sqlite3.connect(tmp_db) as connection:
        connection.execute("DROP INDEX idx_windows_eventlog_channel")
        connection.execute(
            "ALTER TABLE windows_eventlog_sources "
            "RENAME TO windows_eventlog_sources_v3"
        )
        connection.execute(
            """CREATE TABLE windows_eventlog_sources (
                source_id TEXT PRIMARY KEY,
                channel TEXT NOT NULL CHECK (channel IN ('Security', 'System')),
                generation_id TEXT NOT NULL,
                last_record_id INTEGER NOT NULL DEFAULT 0 CHECK (last_record_id >= 0),
                cursor_version INTEGER NOT NULL DEFAULT 0 CHECK (cursor_version >= 0),
                initialized INTEGER NOT NULL DEFAULT 0 CHECK (initialized IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO windows_eventlog_sources
               (source_id, channel, generation_id, last_record_id, cursor_version,
                initialized, created_at, updated_at)
               SELECT source_id, channel, generation_id, last_record_id, cursor_version,
                      initialized, created_at, updated_at
               FROM windows_eventlog_sources_v3"""
        )
        connection.execute("DROP TABLE windows_eventlog_sources_v3")
        connection.execute(
            "CREATE INDEX idx_windows_eventlog_channel "
            "ON windows_eventlog_sources(channel, updated_at DESC)"
        )
        connection.execute("PRAGMA user_version = 2")

    db.init_db()

    with sqlite3.connect(tmp_db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    migrated = get_source("security-main")
    assert migrated is not None
    assert migrated["generation_id"] == original["generation_id"]
    assert migrated["last_record_id"] == 42
    assert migrated["cursor_version"] == committed["cursor_version"]
    assert migrated["initialized"] is True

    powershell = register_source(
        "powershell-main", "Microsoft-Windows-PowerShell/Operational"
    )
    assert powershell["channel"] == "Microsoft-Windows-PowerShell/Operational"
    assert powershell["last_record_id"] == 0
