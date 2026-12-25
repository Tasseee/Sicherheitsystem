"""Regression tests for Phase-9 SQLite migration and cursor ingestion."""
import hashlib
import sqlite3
from pathlib import Path

import pytest

from collector.cursor import MAX_LOG_LINE_BYTES, collect_since_cursor
from normalizer.ssh import parse_line
from storage import db, phase9


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "soc.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    return path


def _line(time_text="14:03:22", message="Failed password for root from 203.0.113.1 port 22 ssh2"):
    return (
        f"Dec 25 {time_text} host-a sshd[100]: {message}\n"
    ).encode("utf-8")


def _source_and_generation(path, source_id="auth-main"):
    phase9.register_log_source(source_id, str(path), [f"{path}.{i}" for i in range(1, 11)])
    generation = phase9.create_generation(
        source_id,
        {"kind": "test-file", "identity": "one"},
        True,
        str(path),
    )
    return generation


def test_v0_to_v1_migration_preserves_existing_event_and_timestamp_api(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE events (
                id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, source TEXT NOT NULL,
                host TEXT NOT NULL, user TEXT, src_ip TEXT, action TEXT NOT NULL, raw TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id TEXT NOT NULL,
                detected_at TEXT NOT NULL, severity TEXT NOT NULL,
                description TEXT NOT NULL, event_count INTEGER NOT NULL CHECK(event_count >= 1)
            )"""
        )
        connection.execute(
            """INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "10000000-0000-4000-8000-000000000001",
                "2024-01-01T00:00:00.123456+00:00",
                "ssh", "host-a", "root", "203.0.113.1", "login_failed", "raw",
            ),
        )
        connection.execute(
            """INSERT INTO findings(rule_id, detected_at, severity, description, event_count)
               VALUES ('ssh_bruteforce', '2024-01-01T00:01:00+00:00', 'high', 'test', 5)"""
        )
    monkeypatch.setattr(db, "DB_PATH", str(path))

    db.init_db()
    db.init_db()  # migration is idempotent

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        event = connection.execute(
            "SELECT timestamp, timestamp_us FROM events WHERE host='host-a'"
        ).fetchone()
        assert event == ("2024-01-01T00:00:00.123456+00:00", 1704067200123456)
        assert connection.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 1
        indexes = {
            row[1] for row in connection.execute("PRAGMA index_list(events)").fetchall()
        }
        assert "idx_events_timestamp_us" in indexes
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_foreign_keys_enabled_on_every_connection(tmp_db):
    with db._get_conn() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_commit_ingestion_batch_persists_event_source_and_cursor_atomically(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    raw = _line()
    event = parse_line(raw.decode().rstrip("\n"))
    generation = _source_and_generation(path)
    line_hash = hashlib.sha256(raw).hexdigest()

    result = phase9.commit_ingestion_batch(
        source_id="auth-main",
        generation_id=generation["generation_id"],
        expected_cursor_version=0,
        expected_byte_offset=0,
        new_byte_offset=len(raw),
        records=[{
            "start_offset": 0, "end_offset": len(raw),
            "line_hash": line_hash, "event": event,
        }],
        checkpoint_start_offset=0,
        checkpoint_end_offset=len(raw),
        checkpoint_hash=line_hash,
    )

    assert result["inserted"] == 1
    assert result["reused"] == 0
    assert result["event_ids"] == (event.id,)
    saved = phase9.get_generation(generation["generation_id"])
    assert saved["byte_offset"] == len(raw)
    assert saved["cursor_version"] == 1
    assert phase9.get_event_source(generation["generation_id"], 0)["event_id"] == event.id


def test_replay_of_existing_identical_source_position_reuses_event_id(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    generation = _source_and_generation(path)
    raw = _line()
    original = parse_line(raw.decode().rstrip("\n"))
    line_hash = hashlib.sha256(raw).hexdigest()
    db.insert_event(original)
    with db._get_conn() as connection:
        with connection:
            connection.execute(
                """INSERT INTO event_sources
                   (event_id, source_id, generation_id, start_offset, end_offset, line_hash, ingested_at)
                   VALUES (?, ?, ?, 0, ?, ?, '2026-12-25T00:00:00+00:00')""",
                (original.id, "auth-main", generation["generation_id"], len(raw), line_hash),
            )

    replay = parse_line(raw.decode().rstrip("\n"))
    result = phase9.commit_ingestion_batch(
        source_id="auth-main",
        generation_id=generation["generation_id"],
        expected_cursor_version=0,
        expected_byte_offset=0,
        new_byte_offset=len(raw),
        records=[{
            "start_offset": 0, "end_offset": len(raw),
            "line_hash": line_hash, "event": replay,
        }],
    )
    assert result["inserted"] == 0
    assert result["reused"] == 1
    assert result["event_ids"] == (original.id,)
    assert phase9.get_generation(generation["generation_id"])["byte_offset"] == len(raw)


def test_hash_mismatch_aborts_replay_and_leaves_cursor_unchanged(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    generation = _source_and_generation(path)
    raw = _line()
    original = parse_line(raw.decode().rstrip("\n"))
    db.insert_event(original)
    with db._get_conn() as connection:
        with connection:
            connection.execute(
                """INSERT INTO event_sources
                   (event_id, source_id, generation_id, start_offset, end_offset, line_hash, ingested_at)
                   VALUES (?, ?, ?, 0, ?, ?, '2026-12-25T00:00:00+00:00')""",
                (original.id, "auth-main", generation["generation_id"], len(raw), "a" * 64),
            )

    replay = parse_line(raw.decode().rstrip("\n"))
    with pytest.raises(phase9.IngestionIntegrityError):
        phase9.commit_ingestion_batch(
            source_id="auth-main",
            generation_id=generation["generation_id"],
            expected_cursor_version=0,
            expected_byte_offset=0,
            new_byte_offset=len(raw),
            records=[{
                "start_offset": 0, "end_offset": len(raw),
                "line_hash": hashlib.sha256(raw).hexdigest(), "event": replay,
            }],
        )
    saved = phase9.get_generation(generation["generation_id"])
    assert saved["byte_offset"] == 0
    assert saved["cursor_version"] == 0


def test_failure_after_event_insert_rolls_back_entire_batch(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    generation = _source_and_generation(path)
    raw = _line()
    event = parse_line(raw.decode().rstrip("\n"))
    line_hash = hashlib.sha256(raw).hexdigest()
    with db._get_conn() as connection:
        connection.execute(
            """CREATE TRIGGER fail_cursor_update
               BEFORE UPDATE OF byte_offset ON log_source_generations
               BEGIN SELECT RAISE(ABORT, 'injected cursor failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError):
        phase9.commit_ingestion_batch(
            source_id="auth-main",
            generation_id=generation["generation_id"],
            expected_cursor_version=0,
            expected_byte_offset=0,
            new_byte_offset=len(raw),
            records=[{
                "start_offset": 0, "end_offset": len(raw),
                "line_hash": line_hash, "event": event,
            }],
            audit_entries=[{"event_type": "test_audit", "details": {"test": True}}],
        )

    with db._get_conn() as connection:
        assert connection.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM event_sources").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM ingestion_audit").fetchone()[0] == 0
    saved = phase9.get_generation(generation["generation_id"])
    assert saved["byte_offset"] == 0
    assert saved["cursor_version"] == 0


def test_collector_reads_new_complete_lines_and_defers_partial_eof(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    path.write_bytes(_line("14:03:22") + _line("14:03:23", "Accepted password for alice from 203.0.113.2 port 22 ssh2"))
    result = collect_since_cursor("auth-main", str(path))
    assert result["active"]["inserted"] == 2

    idle = collect_since_cursor("auth-main", str(path))
    assert idle["active"]["inserted"] == 0

    partial = b"Dec 25 14:03:24 host-a sshd[101]: Failed password for admin"
    with path.open("ab") as handle:
        handle.write(partial)
    result = collect_since_cursor("auth-main", str(path))
    assert result["active"]["inserted"] == 0

    with path.open("ab") as handle:
        handle.write(b" from 203.0.113.3 port 22 ssh2\n")
    result = collect_since_cursor("auth-main", str(path))
    assert result["active"]["inserted"] == 1
    assert len(db.get_recent_events(10)) == 3


def test_oversized_partial_line_discard_survives_next_poll(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    path.write_bytes(b"x" * (MAX_LOG_LINE_BYTES + 1))

    first = collect_since_cursor(
        "auth-main", str(path), max_batch_bytes=MAX_LOG_LINE_BYTES + 1
    )
    generation_id = first["active_generation_id"]
    saved = phase9.get_generation(generation_id)
    assert saved["discard_active"] == 1
    assert saved["discard_start_offset"] == 0
    assert db.get_recent_events(10) == []

    with path.open("ab") as handle:
        handle.write(b"tail\n")
        handle.write(_line())
    second = collect_since_cursor("auth-main", str(path))
    assert second["active"]["inserted"] == 1
    audits = phase9.get_audit_entries("auth-main")
    assert any(item["event_type"] == "oversized_line_discarded" for item in audits)
    assert len(db.get_recent_events(10)) == 1
    saved = phase9.get_generation(generation_id)
    assert saved["discard_active"] == 0
    assert saved["discard_start_offset"] is None


def test_rotation_rename_uses_identity_matched_candidate_and_new_active_file(tmp_db, tmp_path):
    active = tmp_path / "auth.log"
    rotated = tmp_path / "auth.log.1"
    first_line = _line("14:03:22")
    second_line = _line("14:03:23", "Failed password for alice from 203.0.113.2 port 22 ssh2")
    third_line = _line("14:03:24", "Accepted password for root from 203.0.113.3 port 22 ssh2")
    active.write_bytes(first_line)
    initial = collect_since_cursor("auth-main", str(active))
    old_generation_id = initial["active_generation_id"]
    with active.open("ab") as handle:
        handle.write(second_line)
    active.rename(rotated)
    active.write_bytes(third_line)

    after_rotation = collect_since_cursor("auth-main", str(active))
    assert after_rotation["active_generation_id"] != old_generation_id
    assert after_rotation["draining"][0]["generation_id"] == old_generation_id
    assert after_rotation["draining"][0]["inserted"] == 1
    assert after_rotation["active"]["inserted"] == 1

    collect_since_cursor("auth-main", str(active))
    old = phase9.get_generation(old_generation_id)
    assert old["status"] == "closed"
    assert len(db.get_recent_events(10)) == 3


def test_copytruncate_checkpoint_mismatch_starts_new_generation(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    path.write_bytes(_line())
    initial = collect_since_cursor("auth-main", str(path))
    old_generation_id = initial["active_generation_id"]

    replacement = _line(message="Failed password for root from 203.0.113.5 port 22 ssh2")
    assert len(replacement) == len(_line())
    path.write_bytes(replacement)

    result = collect_since_cursor("auth-main", str(path))
    assert result["active_generation_id"] != old_generation_id
    old = phase9.get_generation(old_generation_id)
    assert old["status"] == "lost"
    assert any(
        item["event_type"] == "copytruncate_detected"
        for item in phase9.get_audit_entries("auth-main")
    )



def test_identical_copytruncate_checkpoint_is_an_explicit_unobservable_limit(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    raw = _line()
    path.write_bytes(raw)
    first = collect_since_cursor("auth-main", str(path))
    generation_id = first["active_generation_id"]
    assert first["active"]["inserted"] == 1

    # Simulate a truncate-and-rewrite that leaves the same inode, size and
    # checkpoint bytes. This state is intentionally not distinguishable.
    path.write_bytes(raw)
    second = collect_since_cursor("auth-main", str(path))

    assert second["active_generation_id"] == generation_id
    assert second["active"]["inserted"] == 0
    assert phase9.get_generation(generation_id)["status"] == "active"
    assert not any(
        item["event_type"] == "copytruncate_detected"
        for item in phase9.get_audit_entries("auth-main")
    )


def test_stale_cursor_worker_loses_cas_without_partial_writes(tmp_db, tmp_path):
    path = tmp_path / "auth.log"
    generation = _source_and_generation(path)
    raw = _line()
    first_event = parse_line(raw.decode().rstrip("\\n"))
    line_hash = hashlib.sha256(raw).hexdigest()

    phase9.commit_ingestion_batch(
        source_id="auth-main",
        generation_id=generation["generation_id"],
        expected_cursor_version=0,
        expected_byte_offset=0,
        new_byte_offset=len(raw),
        records=[{
            "start_offset": 0, "end_offset": len(raw),
            "line_hash": line_hash, "event": first_event,
        }],
    )

    second_event = parse_line(raw.decode().rstrip("\\n"))
    with pytest.raises(phase9.CursorConflict):
        phase9.commit_ingestion_batch(
            source_id="auth-main",
            generation_id=generation["generation_id"],
            expected_cursor_version=0,
            expected_byte_offset=0,
            new_byte_offset=len(raw),
            records=[{
                "start_offset": 0, "end_offset": len(raw),
                "line_hash": line_hash, "event": second_event,
            }],
        )

    assert phase9.get_generation(generation["generation_id"])["cursor_version"] == 1
    assert phase9.get_generation(generation["generation_id"])["byte_offset"] == len(raw)
    assert len(db.get_recent_events(10)) == 1


@pytest.mark.parametrize("candidate_mode", ["missing", "wrong_identity", "checkpoint_mismatch"])
def test_rotation_without_identity_and_checkpoint_match_marks_generation_lost(
    tmp_db, tmp_path, candidate_mode
):
    active = tmp_path / "auth.log"
    rotated = tmp_path / "auth.log.1"
    unlisted = tmp_path / "auth.log.unlisted"
    first_line = _line("14:03:22")
    active.write_bytes(first_line)
    initial = collect_since_cursor("auth-main", str(active))
    old_generation_id = initial["active_generation_id"]

    if candidate_mode == "missing":
        active.rename(unlisted)
    elif candidate_mode == "wrong_identity":
        active.rename(unlisted)
        rotated.write_bytes(first_line)  # same bytes, different inode/file identity
    else:
        active.rename(rotated)
        rotated.write_bytes(
            _line("14:03:22", "Failed password for root from 203.0.113.9 port 22 ssh2")
        )  # same path/inode, but the committed checkpoint has changed

    active.write_bytes(_line(
        "14:03:23",
        "Accepted password for alice from 203.0.113.2 port 22 ssh2",
    ))
    result = collect_since_cursor("auth-main", str(active))

    old_generation = phase9.get_generation(old_generation_id)
    assert result["active_generation_id"] != old_generation_id
    assert old_generation["status"] == "lost"
    assert result["draining"][0]["status"] == "lost"
    assert any(
        item["event_type"] == "generation_lost"
        and item.get("generation_id") == old_generation_id
        for item in phase9.get_audit_entries("auth-main")
    )
    assert result["active"]["inserted"] == 1
