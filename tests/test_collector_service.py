"""End-to-end tests for the real Phase-9 auth-log polling service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector.service import poll_once, validate_sources_config
from detectors.engine import RuleEvaluationCapacityError
import collector.service as service_module
from storage import db, phase9


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "soc.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    return path


def _auth_line(timestamp: datetime, message: str) -> bytes:
    stamp = timestamp.astimezone(timezone.utc).strftime("%b %d %H:%M:%S")
    return f"{stamp} host-a sshd[1122]: {message}\n".encode("utf-8")


def _failed_success_log(path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    lines = []
    for seconds_before in (55, 45, 35, 25, 15):
        lines.append(_auth_line(
            now - timedelta(seconds=seconds_before),
            "Failed password for root from 8.8.8.8 port 22 ssh2",
        ))
    lines.append(_auth_line(
        now - timedelta(seconds=5),
        "Accepted password for root from 8.8.8.8 port 22 ssh2",
    ))
    path.write_bytes(b"".join(lines))


def _source(source_id: str, path: Path) -> dict:
    return {
        "source_id": source_id,
        "path": str(path),
        "rotation_candidates": [f"{path}.{index}" for index in range(1, 11)],
    }


def test_real_poll_ingests_auth_log_and_runs_both_detection_pipelines(tmp_db, tmp_path):
    log_path = tmp_path / "auth.log"
    _failed_success_log(log_path)

    result = poll_once([_source("host-a-auth", log_path)])

    assert result["ok"] is True
    assert result["correlation_skipped"] is False
    assert result["events_loaded"] == 6
    assert result["yaml_candidates"] >= 1
    assert result["temporal_candidates"] == 1
    assert result["occurrences_created"] >= 2
    assert len(db.get_recent_events(20)) == 6

    recent = db.get_recent_findings(20)
    assert {row["detected_at"] for row in recent} == {result["evaluation_time_utc"]}
    rule_ids = {row["rule_id"] for row in recent}
    assert "temporal_failed_login_then_success" in rule_ids
    assert any(rule_id in {"ssh_bruteforce", "root_login_external"} for rule_id in rule_ids)

    # A second poll sees the same stored evidence, but creates no duplicate
    # logical occurrence or duplicate Finding row.
    second = poll_once([_source("host-a-auth", log_path)])
    assert second["ok"] is True
    assert second["events_loaded"] == 6
    assert second["occurrences_created"] == 0
    assert second["occurrences_unchanged"] >= 2
    assert len(db.get_recent_findings(20)) == len(recent)


def test_failed_source_skips_correlation_for_the_whole_cycle(tmp_db, tmp_path):
    good_path = tmp_path / "auth-good.log"
    missing_path = tmp_path / "auth-not-ready.log"
    _failed_success_log(good_path)

    first = poll_once([
        _source("source-a", good_path),
        _source("source-b", missing_path),
    ])

    assert first["ok"] is False
    assert first["correlation_skipped"] is True
    assert len(db.get_recent_events(20)) == 6
    assert db.get_recent_findings(20) == []
    assert any(
        item["event_type"] == "poll_error"
        for item in phase9.get_audit_entries("source-b")
    )

    # Once the missing source is available, both sources complete a poll and
    # the previously committed events are correlated at the shared run time.
    missing_path.write_bytes(b"")
    recovered = poll_once([
        _source("source-a", good_path),
        _source("source-b", missing_path),
    ])
    assert recovered["ok"] is True
    assert recovered["correlation_skipped"] is False
    assert recovered["temporal_candidates"] == 1
    assert db.get_recent_findings(20)


def test_source_config_defaults_and_validation(tmp_path):
    path = tmp_path / "auth.log"
    config = validate_sources_config({
        "sources": [{"source_id": "local", "path": str(path)}]
    })
    assert config["poll_interval_seconds"] == 10
    assert config["horizon_seconds"] == 3600
    assert config["max_events"] == 100_000
    assert config["telegram_alerts"] is False
    assert config["sources"][0]["rotation_candidates"] == [
        f"{path}.{index}" for index in range(1, 11)
    ]

    with pytest.raises(ValueError, match="duplicate source_id"):
        validate_sources_config({
            "sources": [
                {"source_id": "same", "path": str(path)},
                {"source_id": "same", "path": str(path)},
            ]
        })

    with pytest.raises(ValueError, match="at least one source"):
        validate_sources_config({
            "sources": [{"source_id": "disabled", "path": str(path), "enabled": False}]
        })

    with pytest.raises(ValueError, match="max_events must not exceed"):
        validate_sources_config({
            "sources": [{"source_id": "local", "path": str(path)}],
            "max_events": 100_001,
        })


def test_yaml_occurrence_candidate_has_stable_evidence_identity(tmp_db, tmp_path):
    from detectors.engine import evaluate_candidates, load_rules

    log_path = tmp_path / "auth.log"
    _failed_success_log(log_path)
    poll_once([_source("host-a-auth", log_path)])

    now = datetime.now(timezone.utc)
    start_us = db._timestamp_us((now - timedelta(hours=2)).isoformat())
    end_us = db._timestamp_us((now + timedelta(seconds=1)).isoformat())
    from storage.correlation import get_events_for_correlation
    from normalizer.schema import Event

    rows = get_events_for_correlation(start_us, end_us)
    events = [Event.from_dict(row["event"]) for row in rows]
    rules = load_rules(Path(__file__).resolve().parents[1] / "src" / "detectors" / "rules.yaml")
    first = evaluate_candidates(events, rules)
    second = evaluate_candidates(events, rules)
    assert first
    assert [item.occurrence_key for item in first] == [item.occurrence_key for item in second]
    assert [item.evidence_fingerprint for item in first] == [
        item.evidence_fingerprint for item in second
    ]



def test_late_evidence_updates_yaml_occurrence_without_creating_a_second_one(tmp_db, tmp_path):
    log_path = tmp_path / "auth.log"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    lines = []
    for seconds_before in (55, 45, 35, 25, 15, 5):
        lines.append(_auth_line(
            now - timedelta(seconds=seconds_before),
            "Failed password for root from 8.8.8.8 port 22 ssh2",
        ))
    log_path.write_bytes(b"".join(lines))
    source = _source("yaml-late-evidence", log_path)

    first = poll_once([source])
    assert first["ok"] is True
    yaml_key = "ssh_bruteforce"
    first_occurrences = [
        item for item in phase9.get_recent_audit_entries(20)
        if item["event_type"] == "correlation_success"
    ]
    assert first_occurrences
    with db._get_conn() as connection:
        before = connection.execute(
            "SELECT occurrence_key, evidence_fingerprint, finding_id "
            "FROM finding_occurrences WHERE rule_id=?",
            (yaml_key,),
        ).fetchall()
    assert len(before) >= 1
    old_ids = {row["occurrence_key"] for row in before}

    # Add an earlier event inside the same detection cluster. The end/trigger
    # event remains stable, so the existing logical occurrence must be updated.
    earlier = _auth_line(
        now - timedelta(seconds=50),
        "Failed password for root from 8.8.8.8 port 22 ssh2",
    )
    with log_path.open("ab") as handle:
        handle.write(earlier)
    second = poll_once([source])
    assert second["ok"] is True

    with db._get_conn() as connection:
        after = connection.execute(
            "SELECT occurrence_key, evidence_fingerprint, finding_id "
            "FROM finding_occurrences WHERE rule_id=?",
            (yaml_key,),
        ).fetchall()
    assert {row["occurrence_key"] for row in after} == old_ids
    assert {row["finding_id"] for row in after} == {row["finding_id"] for row in before}
    assert {
        row["evidence_fingerprint"] for row in after
    } != {
        row["evidence_fingerprint"] for row in before
    }
    assert second["occurrences_updated"] >= 1


def test_yaml_capacity_error_skips_entire_correlation_persistence(tmp_db, tmp_path, monkeypatch):
    log_path = tmp_path / "auth.log"
    _failed_success_log(log_path)

    def capacity_error(*args, **kwargs):
        raise RuleEvaluationCapacityError("injected global YAML result limit")

    monkeypatch.setattr(service_module, "evaluate_candidates", capacity_error)
    result = poll_once([_source("capacity-source", log_path)])

    assert result["ok"] is False
    assert result["correlation_skipped"] is True
    assert db.get_recent_events(20)
    assert db.get_recent_findings(20) == []
    assert any(
        item["event_type"] == "correlation_capacity_error"
        for item in phase9.get_audit_entries("capacity-source")
    )


def test_service_counts_events_read_from_rotated_and_active_generations(tmp_db, tmp_path):
    active = tmp_path / "auth.log"
    rotated = tmp_path / "auth.log.1"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    active.write_bytes(_auth_line(
        now - timedelta(seconds=20),
        "Failed password for root from 8.8.8.8 port 22 ssh2",
    ))
    source = _source("rotation-count-source", active)

    first = poll_once([source])
    assert first["ok"] is True
    assert first["source_results"][0]["inserted"] == 1

    with active.open("ab") as handle:
        handle.write(_auth_line(
            now - timedelta(seconds=10),
            "Failed password for root from 8.8.8.8 port 22 ssh2",
        ))
    active.rename(rotated)
    active.write_bytes(_auth_line(
        now - timedelta(seconds=5),
        "Accepted password for root from 8.8.8.8 port 22 ssh2",
    ))

    second = poll_once([source])
    assert second["ok"] is True
    assert second["source_results"][0]["inserted"] == 2

    audit = [
        item for item in phase9.get_audit_entries("rotation-count-source")
        if item["event_type"] == "poll_success"
    ][-1]
    assert audit["details"]["inserted"] == 2
    assert audit["details"]["draining_generations"] == 1
