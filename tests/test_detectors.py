"""Detection tests for grouping, suppression, validation and distributed SSH attempts."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from detectors.engine import _matches, evaluate, load_rules
from normalizer.schema import Event

BASE = datetime(2025, 12, 25, 14, 0, 0, tzinfo=timezone.utc)


def make_event(ts_offset_s, action="login_failed", user="root", src_ip="1.2.3.4", host="h"):
    return Event(
        id=str(uuid4()),
        timestamp=(BASE + timedelta(seconds=ts_offset_s)).isoformat(),
        source="ssh",
        host=host,
        action=action,
        raw="r",
        user=user,
        src_ip=src_ip,
    )


def _rules():
    return load_rules("src/detectors/rules.yaml")


def test_bruteforce_triggers():
    findings = evaluate([make_event(i) for i in range(5)], _rules())
    brute = [finding for finding in findings if finding.rule_id == "ssh_bruteforce"]
    assert len(brute) == 1
    assert brute[0].severity == "high"
    assert brute[0].event_count == 5


def test_bruteforce_no_trigger_below_threshold():
    findings = evaluate([make_event(i) for i in range(4)], _rules())
    assert not any(finding.rule_id == "ssh_bruteforce" for finding in findings)


def test_bruteforce_separate_ips():
    events = [make_event(i, src_ip="1.1.1.1") for i in range(5)]
    events += [make_event(i, src_ip="2.2.2.2") for i in range(3)]
    findings = evaluate(events, _rules())
    brute = [finding for finding in findings if finding.rule_id == "ssh_bruteforce"]
    assert len(brute) == 1
    assert brute[0].event_count == 5


def test_root_external_login():
    events = [make_event(0, action="login_success", user="root", src_ip="9.9.9.9")]
    findings = evaluate(events, _rules())
    assert any(finding.rule_id == "root_login_external" for finding in findings)


def test_root_local_login_excluded():
    events = [
        make_event(0, action="login_success", user="root", src_ip="127.0.0.1"),
        make_event(1, action="login_success", user="root", src_ip="192.168.1.20"),
    ]
    findings = evaluate(events, _rules())
    assert not any(finding.rule_id == "root_login_external" for finding in findings)


def test_single_failed_login_baseline():
    findings = evaluate([make_event(0)], _rules())
    assert any(finding.rule_id == "single_failed_login" for finding in findings)


def test_window_enforced():
    findings = evaluate([make_event(i * 200) for i in range(5)], _rules())
    assert not any(finding.rule_id == "ssh_bruteforce" for finding in findings)


def test_matches_helper():
    event = make_event(0)
    assert _matches(event, {"action": "login_failed"}, None)
    assert not _matches(event, {"action": "login_success"}, None)
    assert not _matches(event, {"action": "login_failed"}, {"src_ip": ["1.2.3.4"]})


def test_baseline_is_suppressed_when_bruteforce_rule_covers_same_events():
    findings = evaluate([make_event(i) for i in range(5)], _rules())
    assert sum(f.rule_id == "ssh_bruteforce" for f in findings) == 1
    assert not any(f.rule_id == "single_failed_login" for f in findings)


def test_overlapping_bruteforce_windows_merge_to_one_finding():
    findings = evaluate([make_event(i) for i in range(8)], _rules())
    brute = [f for f in findings if f.rule_id == "ssh_bruteforce"]
    assert len(brute) == 1
    assert brute[0].event_count == 8


def test_distributed_failed_logins_trigger_for_same_user():
    events = [
        make_event(0, user="alice", src_ip="198.51.100.11"),
        make_event(20, user="alice", src_ip="198.51.100.11"),
        make_event(40, user="alice", src_ip="198.51.100.12"),
        make_event(60, user="alice", src_ip="198.51.100.12"),
        make_event(80, user="alice", src_ip="198.51.100.13"),
        make_event(100, user="alice", src_ip="198.51.100.13"),
    ]
    findings = evaluate(events, _rules())
    distributed = [f for f in findings if f.rule_id == "distributed_ssh_failures"]
    assert len(distributed) == 1
    assert distributed[0].event_count == 6


def test_distributed_rule_requires_three_distinct_sources():
    events = [make_event(i, user="alice", src_ip="198.51.100.11") for i in range(3)]
    events += [make_event(i + 3, user="alice", src_ip="198.51.100.12") for i in range(3)]
    findings = evaluate(events, _rules())
    assert not any(f.rule_id == "distributed_ssh_failures" for f in findings)


def test_distributed_rule_enforces_time_window():
    offsets = [0, 1, 400, 401, 800, 801]
    ips = [
        "198.51.100.11", "198.51.100.11",
        "198.51.100.12", "198.51.100.12",
        "198.51.100.13", "198.51.100.13",
    ]
    events = [make_event(t, user="alice", src_ip=ip) for t, ip in zip(offsets, ips)]
    findings = evaluate(events, _rules())
    assert not any(f.rule_id == "distributed_ssh_failures" for f in findings)


def test_missing_source_ip_is_not_a_shared_group():
    findings = evaluate([make_event(i, src_ip=None) for i in range(6)], _rules())
    assert not any(f.rule_id == "ssh_bruteforce" for f in findings)


def test_invalid_timestamp_is_skipped_without_aborting_valid_detection(caplog):
    invalid = make_event(1)
    invalid.timestamp = "not-a-timestamp"
    events = [make_event(i) for i in range(5)] + [invalid]
    brute = [f for f in evaluate(events, _rules()) if f.rule_id == "ssh_bruteforce"]
    assert len(brute) == 1
    assert brute[0].event_count == 5
    assert "wird übersprungen" in caplog.text


def test_custom_rule_ids_are_allowed(tmp_path):
    import yaml

    custom = [{
        "id": "sudo_activity",
        "description": "Sudo use",
        "severity": "medium",
        "match": {"action": "sudo_command"},
        "group_by": "id",
        "threshold": 1,
        "window_seconds": 1,
    }]
    path = tmp_path / "custom-rules.yaml"
    path.write_text(yaml.safe_dump({"rules": custom}), encoding="utf-8")
    assert load_rules(path)[0]["id"] == "sudo_activity"


def test_rule_suppression_must_reference_an_earlier_rule(tmp_path):
    import yaml

    rules = [
        {"id": "first", "description": "First", "severity": "high", "match": {},
         "suppress_if_matched_by": ["later"]},
        {"id": "later", "description": "Later", "severity": "low", "match": {}},
    ]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"rules": rules}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(path)


def test_distinct_by_requires_min_distinct(tmp_path):
    import yaml

    rules = [{
        "id": "distinct", "description": "Distinct", "severity": "medium",
        "match": {}, "distinct_by": "src_ip", "threshold": 3,
    }]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"rules": rules}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(path)


def test_uncovered_login_still_gets_baseline_finding():
    events = [make_event(i, src_ip="198.51.100.40") for i in range(5)]
    events.append(make_event(200, src_ip="198.51.100.41"))
    findings = evaluate(events, _rules())
    baseline = [f for f in findings if f.rule_id == "single_failed_login"]
    assert len(baseline) == 1
    assert baseline[0].event_count == 1


def test_loader_rejects_unknown_exclude_fields(tmp_path):
    import yaml

    rules = [{
        "id": "rule", "description": "Rule", "severity": "low",
        "match": {}, "exclude": {"made_up": ["x"]},
    }]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"rules": rules}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(path)


def test_loader_rejects_boolean_threshold(tmp_path):
    import yaml

    rules = [{
        "id": "rule", "description": "Rule", "severity": "low",
        "match": {}, "threshold": True,
    }]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"rules": rules}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(path)


def test_separate_bruteforce_bursts_produce_two_findings():
    events = [make_event(i, src_ip="198.51.100.55") for i in range(5)]
    events += [make_event(200 + i, src_ip="198.51.100.55") for i in range(5)]
    brute = [f for f in evaluate(events, _rules()) if f.rule_id == "ssh_bruteforce"]
    assert len(brute) == 2
    assert [f.event_count for f in brute] == [5, 5]
