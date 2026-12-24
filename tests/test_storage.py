"""Tests für SQLite-Storage."""

import sqlite3
from uuid import uuid4

import pytest

from storage import db


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "soc.db"))
    db.init_db()
    return db.DB_PATH


def _mk_event(i=0, **overrides):
    event = {
        "id": str(uuid4()),
        "timestamp": f"2025-12-25T14:0{i}:00+00:00",
        "source": "ssh",
        "host": "mein-pc",
        "user": "root",
        "src_ip": "1.2.3.4",
        "action": "login_failed",
        "raw": f"raw line {i}",
    }
    event.update(overrides)
    return event


def test_init_db_creates_tables(tmp_db):
    with sqlite3.connect(tmp_db) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert "events" in tables
    assert "findings" in tables


def test_insert_event(tmp_db):
    event = _mk_event()
    db.insert_event(event)
    events = db.get_recent_events(10)
    assert len(events) == 1
    assert events[0]["id"] == event["id"]
    assert events[0]["action"] == "login_failed"
    assert events[0]["src_ip"] == "1.2.3.4"


def test_insert_event_generates_defaults(tmp_db):
    db.insert_event({"source": "ssh", "host": "h", "action": "unknown", "raw": "x"})
    events = db.get_recent_events(1)
    assert events[0]["id"]
    assert events[0]["timestamp"]
    assert events[0]["user"] is None
    assert events[0]["src_ip"] is None


def test_insert_finding(tmp_db):
    db.insert_finding({
        "rule_id": "ssh_bruteforce",
        "detected_at": "2025-12-25T14:04:00+00:00",
        "severity": "high",
        "description": "5 fehlgeschlagene Logins",
        "event_count": 5,
    })
    findings = db.get_recent_findings(10)
    assert len(findings) == 1
    assert findings[0]["rule_id"] == "ssh_bruteforce"
    assert findings[0]["severity"] == "high"
    assert findings[0]["event_count"] == 5


def test_get_recent_events_respects_limit_and_order(tmp_db):
    for i in range(5):
        db.insert_event(_mk_event(i))
    events = db.get_recent_events(3)
    assert len(events) == 3
    assert events[0]["timestamp"] >= events[1]["timestamp"] >= events[2]["timestamp"]


def test_invalid_action_is_rejected(tmp_db):
    with pytest.raises(ValueError):
        db.insert_event(_mk_event(action="drop_table"))


def test_negative_limit_is_rejected(tmp_db):
    with pytest.raises(ValueError):
        db.get_recent_events(-1)
