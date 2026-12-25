"""Tests for Phase-9 event-time correlation, storage bounds and idempotent occurrences."""
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from detectors.correlation import (
    CorrelationCapacityError,
    EventIdentityConflict,
    FindingCandidate,
    RULE_LOGIN_SEQUENCE,
    RULE_SUDO_ACCOUNT_SEQUENCE,
    correlate_events,
)
import detectors.engine as engine_module
from detectors.engine import RuleEvaluationCapacityError, evaluate_candidates
from normalizer.schema import Event, Finding
import storage.correlation as storage_correlation
from storage import db
from storage.correlation import (
    CorrelationPersistenceError,
    CorrelationStorageCapacityError,
    get_events_for_correlation,
    get_finding_occurrence,
    persist_finding_candidates,
)

EVAL = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "soc.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    return path


def make_event(action, timestamp, *, host="host-a", user="alice", src_ip="203.0.113.8", event_id=None, raw=None):
    value = timestamp.isoformat()
    return Event(
        id=event_id or str(uuid4()),
        timestamp=value,
        source="ssh",
        host=host,
        action=action,
        raw=raw or f"{action} {timestamp.isoformat()}",
        user=user,
        src_ip=src_ip,
    )


def save(events):
    for event in events:
        db.insert_event(event)


def load_all():
    start = int((EVAL - timedelta(hours=1, seconds=600)).timestamp() * 1_000_000)
    end = int(EVAL.timestamp() * 1_000_000)
    return get_events_for_correlation(start, end)


def test_case_a_five_failures_then_success_produces_medium_candidate(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - i * 4))
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1))
    save(events + [trigger])

    candidates = correlate_events(load_all(), EVAL)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.finding.rule_id == RULE_LOGIN_SEQUENCE
    assert candidate.finding.severity == "medium"
    assert candidate.finding.event_count == 6
    assert candidate.trigger_event_id == trigger.id
    assert set(candidate.evidence_event_ids) == {event.id for event in events + [trigger]}
    assert "Kompromittierung" in candidate.finding.description


def test_case_a_lookback_lower_boundary_is_inclusive(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=300)),
        *[
            make_event("login_failed", EVAL - timedelta(seconds=200 - i * 20))
            for i in range(4)
        ],
        make_event("login_success", EVAL - timedelta(seconds=1)),
    ]
    save(events)
    assert len(correlate_events(load_all(), EVAL)) == 1


def test_case_a_failure_before_lookback_does_not_count(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=302)),
        *[
            make_event("login_failed", EVAL - timedelta(seconds=200 - i * 20))
            for i in range(4)
        ],
        make_event("login_success", EVAL - timedelta(seconds=1)),
    ]
    save(events)
    assert correlate_events(load_all(), EVAL) == []


def test_same_timestamp_batch_cannot_create_login_sequence(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=10))
        for _ in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=10))
    save(events + [trigger])
    assert correlate_events(load_all(), EVAL) == []


def test_case_b_same_host_without_user_produces_low_candidate(tmp_db):
    sudo = make_event("sudo_command", EVAL - timedelta(seconds=20), user="root")
    added = make_event("user_added", EVAL - timedelta(seconds=1), user=None)
    save([sudo, added])

    candidates = correlate_events(load_all(), EVAL)
    assert len(candidates) == 1
    assert candidates[0].finding.rule_id == RULE_SUDO_ACCOUNT_SEQUENCE
    assert candidates[0].finding.severity == "low"
    assert candidates[0].finding.event_count == 2
    assert "nicht" in candidates[0].finding.description


def test_case_b_maintenance_sequence_is_expected_low_severity_finding(tmp_db):
    sudo = make_event("sudo_command", EVAL - timedelta(seconds=15), user="admin")
    added = make_event("user_added", EVAL - timedelta(seconds=1), user="new-account")
    save([sudo, added])
    candidates = correlate_events(load_all(), EVAL)
    assert len(candidates) == 1
    assert candidates[0].finding.severity == "low"


def test_same_username_on_different_hosts_never_cross_correlates(tmp_db):
    failed = [
        make_event("login_failed", EVAL - timedelta(seconds=20 - i), host="host-a", user="root")
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1), host="host-b", user="root")
    save(failed + [trigger])
    assert correlate_events(load_all(), EVAL) == []


def test_host_case_and_unicode_normalization_match_for_grouping(tmp_db):
    failed = [
        make_event("login_failed", EVAL - timedelta(seconds=20 - i), host="  HOST-A  ")
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1), host="host-a")
    save(failed + [trigger])
    assert len(correlate_events(load_all(), EVAL)) == 1


def test_future_and_exact_evaluation_time_are_excluded(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=20 - i))
        for i in range(5)
    ]
    at_end = make_event("login_success", EVAL)
    future = make_event("login_success", EVAL + timedelta(microseconds=1))
    save(events + [at_end, future])
    assert correlate_events(load_all(), EVAL) == []

    # At a later evaluation time the former right-edge event is inside the horizon.
    next_eval = EVAL + timedelta(seconds=1)
    start = int((next_eval - timedelta(hours=1, seconds=600)).timestamp() * 1_000_000)
    end = int(next_eval.timestamp() * 1_000_000)
    later_events = get_events_for_correlation(start, end)
    assert any(item["event"]["id"] == at_end.id for item in later_events)
    assert correlate_events(later_events, next_eval)


def test_duplicate_event_id_with_conflicting_content_aborts(tmp_db):
    original = make_event("login_failed", EVAL - timedelta(seconds=20))
    conflicting = make_event(
        "login_failed", EVAL - timedelta(seconds=20),
        event_id=original.id, raw="different raw content",
    )
    with pytest.raises(EventIdentityConflict):
        correlate_events([original, conflicting], EVAL)


def test_storage_capacity_counts_full_load_range_across_hosts(tmp_db):
    save([
        make_event("login_failed", EVAL - timedelta(seconds=900), host="host-a"),
        make_event("login_failed", EVAL - timedelta(seconds=10), host="host-b"),
    ])
    start = int((EVAL - timedelta(seconds=1200)).timestamp() * 1_000_000)
    end = int(EVAL.timestamp() * 1_000_000)
    with pytest.raises(CorrelationStorageCapacityError):
        get_events_for_correlation(start, end, max_events=1)


def test_storage_query_is_right_exclusive_and_keeps_microseconds(tmp_db):
    inside = make_event(
        "login_failed",
        EVAL - timedelta(seconds=1, microseconds=123456),
    )
    at_end = make_event("login_failed", EVAL)
    save([inside, at_end])

    start = int((EVAL - timedelta(seconds=10)).timestamp() * 1_000_000)
    end = int(EVAL.timestamp() * 1_000_000)
    loaded = get_events_for_correlation(start, end)
    assert [item["event"]["id"] for item in loaded] == [inside.id]
    assert loaded[0]["timestamp_us"] % 1_000_000 == 876544


def test_occurrence_persistence_is_idempotent_and_late_evidence_updates_same_key(tmp_db):
    failures = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - i * 4))
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1))
    save(failures + [trigger])
    first = correlate_events(load_all(), EVAL)
    assert len(first) == 1
    first_candidate = first[0]

    assert persist_finding_candidates(first) == {"created": 1, "updated": 0, "unchanged": 0}
    assert persist_finding_candidates(first) == {"created": 0, "updated": 0, "unchanged": 1}

    late_evidence = make_event("login_failed", EVAL - timedelta(seconds=35))
    db.insert_event(late_evidence)
    second = correlate_events(load_all(), EVAL)
    assert len(second) == 1
    assert second[0].occurrence_key == first_candidate.occurrence_key
    assert second[0].evidence_fingerprint != first_candidate.evidence_fingerprint

    assert persist_finding_candidates(second) == {"created": 0, "updated": 1, "unchanged": 0}
    stored = get_finding_occurrence(first_candidate.occurrence_key)
    assert stored["event_count"] == 7
    assert stored["detected_at"] == EVAL.isoformat()
    assert set(stored["evidence_event_ids"]) == {
        event.id for event in failures + [trigger, late_evidence]
    }


def test_evidence_update_failure_after_delete_rolls_back_old_links(tmp_db):
    failures = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - i * 4))
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1))
    save(failures + [trigger])
    first = correlate_events(load_all(), EVAL)
    persist_finding_candidates(first)
    key = first[0].occurrence_key
    before = get_finding_occurrence(key)

    late_evidence = make_event("login_failed", EVAL - timedelta(seconds=35))
    db.insert_event(late_evidence)
    second = correlate_events(load_all(), EVAL)
    assert second[0].evidence_fingerprint != first[0].evidence_fingerprint

    with db._get_conn() as connection:
        connection.execute(
            f"""CREATE TRIGGER fail_new_evidence
                BEFORE INSERT ON finding_events
                WHEN NEW.event_id = '{late_evidence.id}'
                BEGIN SELECT RAISE(ABORT, 'injected evidence write failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError):
        persist_finding_candidates(second)

    after = get_finding_occurrence(key)
    assert after["evidence_fingerprint"] == before["evidence_fingerprint"]
    assert after["event_count"] == before["event_count"]
    assert after["evidence_event_ids"] == before["evidence_event_ids"]


def test_finding_occurrence_rule_and_trigger_cannot_change(tmp_db):
    failures = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - i * 4))
        for i in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1))
    save(failures + [trigger])
    candidate = correlate_events(load_all(), EVAL)[0]
    persist_finding_candidates([candidate])

    wrong = type(candidate)(
        finding=candidate.finding,
        occurrence_key=candidate.occurrence_key,
        evidence_event_ids=candidate.evidence_event_ids,
        evidence_fingerprint=candidate.evidence_fingerprint,
        trigger_event_id=failures[0].id,
    )
    with pytest.raises(CorrelationPersistenceError):
        persist_finding_candidates([wrong])


def test_case_b_lookback_lower_boundary_is_inclusive(tmp_db):
    trigger_time = EVAL - timedelta(seconds=1)
    sudo = make_event("sudo_command", trigger_time - timedelta(seconds=600))
    added = make_event("user_added", trigger_time, user=None)
    save([sudo, added])
    candidates = correlate_events(load_all(), EVAL)
    assert len(candidates) == 1
    assert candidates[0].finding.rule_id == RULE_SUDO_ACCOUNT_SEQUENCE


def test_case_b_sudo_just_outside_lookback_does_not_count(tmp_db):
    trigger_time = EVAL - timedelta(seconds=1)
    sudo = make_event("sudo_command", trigger_time - timedelta(seconds=601))
    added = make_event("user_added", trigger_time, user=None)
    save([sudo, added])
    assert correlate_events(load_all(), EVAL) == []


def test_same_timestamp_sudo_and_user_added_cannot_correlate(tmp_db):
    when = EVAL - timedelta(seconds=10)
    save([
        make_event("sudo_command", when, user="admin"),
        make_event("user_added", when, user=None),
    ])
    assert correlate_events(load_all(), EVAL) == []


def test_horizon_start_trigger_and_lookback_are_inclusive_but_capacity_is_global(tmp_db):
    horizon_start = EVAL - timedelta(seconds=3600)
    failures = [
        make_event("login_failed", horizon_start - timedelta(seconds=300 - index * 60))
        for index in range(5)
    ]
    trigger = make_event("login_success", horizon_start)
    filler = make_event(
        "unknown",
        EVAL - timedelta(seconds=100),
        host="other-host",
        user="other-user",
    )
    save(failures + [trigger, filler])

    load_start = int((EVAL - timedelta(seconds=4200)).timestamp() * 1_000_000)
    load_end = int(EVAL.timestamp() * 1_000_000)
    with pytest.raises(CorrelationStorageCapacityError):
        get_events_for_correlation(load_start, load_end, max_events=6)

    full_load = get_events_for_correlation(load_start, load_end, max_events=7)
    candidates = correlate_events(full_load, EVAL, horizon_seconds=3600)
    assert len(candidates) == 1
    assert candidates[0].trigger_event_id == trigger.id
    assert candidates[0].finding.event_count == 6


def test_whitespace_only_host_or_user_never_forms_a_correlation_group(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - index * 4), user="   ")
        for index in range(5)
    ]
    events.append(make_event("login_success", EVAL - timedelta(seconds=1), user="   "))
    events.extend([
        make_event("sudo_command", EVAL - timedelta(seconds=20), host="   ", user="admin"),
        make_event("user_added", EVAL - timedelta(seconds=1), host="   ", user=None),
    ])
    save(events)
    assert correlate_events(load_all(), EVAL) == []


def test_phase9_keeps_public_event_and_finding_contracts_unchanged(tmp_db):
    events = [
        make_event("login_failed", EVAL - timedelta(seconds=30 - index * 4))
        for index in range(5)
    ]
    trigger = make_event("login_success", EVAL - timedelta(seconds=1))
    save(events + [trigger])

    public_event = db.get_recent_events(1)[0]
    assert set(public_event) == {
        "id", "timestamp", "source", "host", "user", "src_ip", "action", "raw"
    }
    Event.from_dict(public_event).validate()

    candidate = correlate_events(load_all(), EVAL)[0]
    persist_finding_candidates([candidate])
    public_finding = db.get_recent_findings(1)[0]
    assert set(public_finding) == {
        "rule_id", "detected_at", "severity", "description", "event_count"
    }


def test_yaml_rule_candidates_fail_closed_at_global_candidate_limit(tmp_db, monkeypatch):
    monkeypatch.setattr(engine_module, "MAX_RULE_FINDING_CANDIDATES", 2)
    events = [
        make_event("unknown", EVAL - timedelta(seconds=index), host=f"host-{index}")
        for index in range(3)
    ]
    rule = {
        "id": "test_unknown_event",
        "description": "Testregel für harte Kandidatengrenze",
        "severity": "low",
        "match": {"action": "unknown"},
        "threshold": 1,
        "window_seconds": 60,
        "group_by": "id",
    }
    with pytest.raises(RuleEvaluationCapacityError):
        evaluate_candidates(events, [rule], evaluation_time_utc=EVAL)


def test_persistent_candidate_limit_fails_before_any_database_write(tmp_db, monkeypatch):
    monkeypatch.setattr(storage_correlation, "MAX_FINDING_CANDIDATES", 2)
    candidates = []
    for index in range(3):
        event_id = str(uuid4())
        evidence_ids = (event_id,)
        fingerprint = hashlib.sha256(
            json.dumps(
                evidence_ids, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        occurrence_key = hashlib.sha256(
            f"occurrence-{index}".encode("utf-8")
        ).hexdigest()
        candidates.append(FindingCandidate(
            finding=Finding(
                rule_id="test_rule",
                detected_at=EVAL.isoformat(),
                severity="low",
                description="Capacity-boundary test",
                event_count=1,
            ),
            occurrence_key=occurrence_key,
            evidence_event_ids=evidence_ids,
            evidence_fingerprint=fingerprint,
            trigger_event_id=event_id,
        ))

    with pytest.raises(CorrelationStorageCapacityError):
        persist_finding_candidates(candidates)
    assert db.get_recent_findings(10) == []


def test_per_candidate_evidence_link_limit_is_enforced(tmp_db, monkeypatch):
    monkeypatch.setattr(storage_correlation, "MAX_EVIDENCE_PER_CANDIDATE", 2)
    evidence_ids = tuple(sorted(str(uuid4()) for _ in range(3)))
    fingerprint = hashlib.sha256(
        json.dumps(
            evidence_ids, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    candidate = FindingCandidate(
        finding=Finding(
            rule_id="test_rule",
            detected_at=EVAL.isoformat(),
            severity="low",
            description="Per-candidate evidence capacity test",
            event_count=3,
        ),
        occurrence_key=hashlib.sha256(b"test-overflow").hexdigest(),
        evidence_event_ids=evidence_ids,
        evidence_fingerprint=fingerprint,
        trigger_event_id=evidence_ids[0],
    )
    with pytest.raises(CorrelationStorageCapacityError):
        persist_finding_candidates([candidate])
    assert db.get_recent_findings(10) == []


def test_yaml_rule_evidence_links_fail_closed_at_global_run_limit(tmp_db, monkeypatch):
    monkeypatch.setattr(engine_module, "MAX_RULE_EVIDENCE_LINKS_PER_RUN", 2)
    events = [
        make_event("unknown", EVAL - timedelta(seconds=index), host=f"host-{index}")
        for index in range(3)
    ]
    rule = {
        "id": "test_unknown_event",
        "description": "Testregel für harte Evidenzlink-Grenze",
        "severity": "low",
        "match": {"action": "unknown"},
        "threshold": 1,
        "window_seconds": 60,
        "group_by": "id",
    }
    with pytest.raises(RuleEvaluationCapacityError):
        evaluate_candidates(events, [rule], evaluation_time_utc=EVAL)


def test_persistent_evidence_link_limit_fails_before_transaction(tmp_db, monkeypatch):
    monkeypatch.setattr(storage_correlation, "MAX_EVIDENCE_LINKS_PER_RUN", 2)
    candidates = []
    for index in range(3):
        event_id = str(uuid4())
        evidence_ids = (event_id,)
        fingerprint = hashlib.sha256(
            json.dumps(
                evidence_ids, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        candidates.append(FindingCandidate(
            finding=Finding(
                rule_id="test_rule",
                detected_at=EVAL.isoformat(),
                severity="low",
                description="Global evidence link capacity test",
                event_count=1,
            ),
            occurrence_key=hashlib.sha256(f"global-evidence-{index}".encode("utf-8")).hexdigest(),
            evidence_event_ids=evidence_ids,
            evidence_fingerprint=fingerprint,
            trigger_event_id=event_id,
        ))
    with pytest.raises(CorrelationStorageCapacityError):
        persist_finding_candidates(candidates)
    assert db.get_recent_findings(10) == []
