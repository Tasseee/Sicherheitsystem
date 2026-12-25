"""Tests for safe SQLite backup, verification and restore helpers."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest

from storage import db, phase9
from storage.backup import BackupError, backup_database, restore_database, verify_database


@pytest.fixture
def tmp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    database = tmp_path / "soc.db"
    monkeypatch.setattr(db, "DB_PATH", str(database))
    db.init_db()
    return database


def _insert_event() -> str:
    event_id = str(uuid4())
    db.insert_event({
        "id": event_id,
        "timestamp": "2026-12-25T12:00:00+00:00",
        "source": "ssh",
        "host": "test-host",
        "user": "root",
        "src_ip": "203.0.113.10",
        "action": "login_failed",
        "raw": "test auth event",
    })
    return event_id


def test_backup_uses_sqlite_online_snapshot_and_preserves_phase9_tables(
    tmp_db: Path, tmp_path: Path
) -> None:
    event_id = _insert_event()
    phase9.register_log_source("backup-test", "/tmp/auth.log", [])
    destination = tmp_path / "backups" / "soc.sqlite3"

    # Keep a WAL connection open so the backup must include committed WAL data,
    # rather than relying on a plain copy of the main .db file.
    with db._get_conn() as writer:
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute(
            "INSERT INTO ingestion_audit (source_id, event_type, occurred_at, details_json) "
            "VALUES (?, ?, ?, ?)",
            ("backup-test", "test_event", "2026-12-25T12:00:00+00:00", "{}"),
        )
        writer.commit()
        result = backup_database(tmp_db, destination)

    assert result.integrity == "ok"
    assert result.path == str(destination)
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT id FROM events").fetchone()[0] == event_id
        assert connection.execute(
            "SELECT COUNT(*) FROM ingestion_audit WHERE source_id='backup-test'"
        ).fetchone()[0] == 1
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {"log_sources", "log_source_generations", "event_sources", "finding_occurrences"} <= tables


def test_verify_rejects_non_database_file(tmp_path: Path) -> None:
    invalid = tmp_path / "not-a-database.sqlite3"
    invalid.write_bytes(b"not sqlite")

    with pytest.raises(BackupError, match="konnte nicht geprüft werden|Integritätsprüfung"):
        verify_database(invalid)


def test_backup_refuses_to_overwrite_existing_destination(
    tmp_db: Path, tmp_path: Path
) -> None:
    _insert_event()
    destination = tmp_path / "existing.sqlite3"
    destination.write_text("keep this file", encoding="utf-8")

    with pytest.raises(BackupError, match="existiert bereits"):
        backup_database(tmp_db, destination)

    assert destination.read_text(encoding="utf-8") == "keep this file"


def test_restore_creates_verified_new_database_without_touching_source(
    tmp_db: Path, tmp_path: Path
) -> None:
    event_id = _insert_event()
    backup = tmp_path / "backup.sqlite3"
    restored = tmp_path / "recovered" / "soc-restored.sqlite3"

    backup_database(tmp_db, backup)
    result = restore_database(backup, restored)

    assert result.integrity == "ok"
    assert verify_database(restored).integrity == "ok"
    with sqlite3.connect(restored) as connection:
        assert connection.execute("SELECT id FROM events").fetchone()[0] == event_id
    with sqlite3.connect(tmp_db) as connection:
        assert connection.execute("SELECT id FROM events").fetchone()[0] == event_id


def test_restore_refuses_existing_target_and_leaves_it_unchanged(
    tmp_db: Path, tmp_path: Path
) -> None:
    _insert_event()
    backup = tmp_path / "backup.sqlite3"
    destination = tmp_path / "existing.sqlite3"
    backup_database(tmp_db, backup)
    destination.write_bytes(b"preserve existing file")

    with pytest.raises(BackupError, match="existiert bereits"):
        restore_database(backup, destination)

    assert destination.read_bytes() == b"preserve existing file"


def test_backup_rejects_same_source_and_destination(tmp_db: Path) -> None:
    with pytest.raises(BackupError, match="dieselbe Datei"):
        backup_database(tmp_db, tmp_db)


def test_verify_reports_supported_schema_and_table_count(tmp_db: Path) -> None:
    result = verify_database(tmp_db)

    assert result.integrity == "ok"
    assert result.schema_version == db.SCHEMA_VERSION
    assert result.table_count >= 8
