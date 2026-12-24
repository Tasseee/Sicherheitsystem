"""Tests für die YAML-basierte Detection-Engine."""

from datetime import datetime, timedelta, timezone

from detectors.engine import _matches, evaluate, load_rules
from normalizer.schema import Event


def make_event(ts_offset_s, action="login_failed", user="root", src_ip="1.2.3.4", host="h"):
    base = datetime(2025, 12, 25, 14, 0, 0, tzinfo=timezone.utc)
    timestamp = (base + timedelta(seconds=ts_offset_s)).isoformat()
    return Event(
        id="test-event-id",
        timestamp=timestamp,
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
