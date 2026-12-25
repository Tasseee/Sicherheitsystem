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


def _findings_for(rule_id, events):
    return [finding for finding in evaluate(events, _rules()) if finding.rule_id == rule_id]


def test_builtin_ruleset_contains_linux_and_windows_rules():
    rules = _rules()
    assert len(rules) == 18
    assert len({rule["id"] for rule in rules}) == 18
    assert sum(rule["id"].startswith("windows_") for rule in rules) == 8
    assert all(rule["match"].get("source") == "ssh" for rule in rules if not rule["id"].startswith("windows_"))
    assert all(
        rule["match"].get("source") in {"windows_security", "windows_system", "windows_powershell"}
        for rule in rules if rule["id"].startswith("windows_")
    )


def test_password_spray_detects_many_users_from_one_source():
    users = ["alice", "bob", "carol", "dave", "erin", "alice", "bob", "carol"]
    events = [
        make_event(i * 20, user=user, src_ip="203.0.113.10")
        for i, user in enumerate(users)
    ]
    findings = _findings_for("password_spray_from_source", events)
    assert len(findings) == 1
    assert findings[0].event_count == 8
    assert not _findings_for("single_failed_login", events)


def test_password_spray_requires_five_distinct_users():
    events = [
        make_event(i * 10, user="alice" if i % 2 == 0 else "bob", src_ip="203.0.113.10")
        for i in range(8)
    ]
    assert not _findings_for("password_spray_from_source", events)


def test_repeated_failures_same_account_detects_slow_single_source_attempts():
    events = [
        make_event(i * 40, user="alice", src_ip="203.0.113.11")
        for i in range(8)
    ]
    findings = _findings_for("repeated_failures_same_account", events)
    assert len(findings) == 1
    assert findings[0].event_count == 8
    assert not _findings_for("single_failed_login", events)


def test_single_account_creation_is_alerted():
    event = make_event(0, action="user_added", user="backup", src_ip=None)
    findings = _findings_for("user_account_created", [event])
    assert len(findings) == 1
    assert findings[0].severity == "medium"


def test_account_creation_burst_aggregates_and_suppresses_single_alerts():
    events = [
        make_event(i * 60, action="user_added", user=f"newuser{i}", src_ip=None, host="host-a")
        for i in range(3)
    ]
    batch = _findings_for("multiple_user_accounts_created", events)
    assert len(batch) == 1
    assert batch[0].event_count == 3
    assert not _findings_for("user_account_created", events)


def test_sudo_burst_detects_repeated_sudo_activity_by_one_user():
    events = [
        make_event(i * 30, action="sudo_command", user="alice", src_ip=None)
        for i in range(5)
    ]
    findings = _findings_for("sudo_command_burst", events)
    assert len(findings) == 1
    assert findings[0].event_count == 5
    assert findings[0].severity == "medium"


def test_repeated_external_root_logins_are_aggregated():
    events = [
        make_event(i * 60, action="login_success", user="root", src_ip="9.9.9.9")
        for i in range(3)
    ]
    repeated = _findings_for("repeated_external_root_logins", events)
    assert len(repeated) == 1
    assert repeated[0].event_count == 3
    assert not _findings_for("root_login_external", events)


def test_single_external_root_login_still_triggers_single_rule():
    event = make_event(0, action="login_success", user="root", src_ip="9.9.9.9")
    assert len(_findings_for("root_login_external", [event])) == 1
    assert not _findings_for("repeated_external_root_logins", [event])


def test_repeated_root_logins_from_private_source_do_not_trigger_external_rule():
    events = [
        make_event(i * 60, action="login_success", user="root", src_ip="192.168.1.10")
        for i in range(3)
    ]
    assert not _findings_for("repeated_external_root_logins", events)


def test_account_creation_burst_is_separated_by_host():
    events = [
        make_event(i * 10, action="user_added", user=f"user{i}", host=f"host-{i}")
        for i in range(3)
    ]
    assert not _findings_for("multiple_user_accounts_created", events)


def test_password_spray_and_distributed_incidents_can_both_trigger():
    events = [
        make_event(0, user="alice", src_ip="203.0.113.10"),
        make_event(1, user="alice", src_ip="203.0.113.10"),
        make_event(2, user="bob", src_ip="203.0.113.10"),
        make_event(3, user="carol", src_ip="203.0.113.10"),
        make_event(4, user="dave", src_ip="203.0.113.10"),
        make_event(5, user="erin", src_ip="203.0.113.10"),
        make_event(6, user="frank", src_ip="203.0.113.10"),
        make_event(7, user="grace", src_ip="203.0.113.10"),
        make_event(10, user="alice", src_ip="203.0.113.11"),
        make_event(11, user="alice", src_ip="203.0.113.11"),
        make_event(12, user="alice", src_ip="203.0.113.12"),
        make_event(13, user="alice", src_ip="203.0.113.12"),
    ]
    rule_ids = {finding.rule_id for finding in evaluate(events, _rules())}
    assert "distributed_ssh_failures" in rule_ids
    assert "password_spray_from_source" in rule_ids


def test_missing_distinct_values_do_not_inflate_event_threshold():
    events = [
        make_event(i * 40, user=f"user{i}", src_ip="203.0.113.20")
        for i in range(5)
    ]
    events.extend(
        make_event(200 + i * 40, user=None, src_ip="203.0.113.20")
        for i in range(3)
    )
    assert not _findings_for("password_spray_from_source", events)


def test_duplicate_event_id_is_only_counted_once():
    event = make_event(0, src_ip="203.0.113.30")
    findings = evaluate([event, event, event, event, event], _rules())
    assert not any(f.rule_id == "ssh_bruteforce" for f in findings)
    baseline = [f for f in findings if f.rule_id == "single_failed_login"]
    assert len(baseline) == 1
    assert baseline[0].event_count == 1


def test_window_boundary_is_inclusive():
    events = [
        make_event(offset, src_ip="203.0.113.40")
        for offset in (0, 15, 30, 45, 60)
    ]
    brute = _findings_for("ssh_bruteforce", events)
    assert len(brute) == 1
    assert brute[0].event_count == 5


def test_group_by_and_distinct_by_cannot_be_the_same_field(tmp_path):
    import yaml

    custom = [{
        "id": "impossible_rule",
        "description": "Unmögliche distinct-Gruppierung",
        "severity": "high",
        "match": {"action": "login_failed"},
        "group_by": "src_ip",
        "distinct_by": "src_ip",
        "min_distinct": 2,
        "threshold": 3,
    }]
    path = tmp_path / "impossible-rules.yaml"
    path.write_text(yaml.safe_dump({"rules": custom}), encoding="utf-8")
    with pytest.raises(ValueError, match="müssen verschieden sein"):
        load_rules(path)


def test_malformed_event_dict_is_skipped_without_aborting_valid_detection(caplog):
    valid = [make_event(i, src_ip="203.0.113.50") for i in range(5)]
    malformed = {
        "timestamp": "2025-12-25T14:00:10+00:00",
        "action": "login_failed",
        "src_ip": "203.0.113.50",
        "user": "alice",
    }
    brute = _findings_for("ssh_bruteforce", valid + [malformed])
    assert len(brute) == 1
    assert brute[0].event_count == 5
    assert "ungültigem Contract" in caplog.text


def test_bruteforce_does_not_suppress_account_wide_failure_cluster():
    events = [
        make_event(i * 10, user="alice", src_ip="203.0.113.60")
        for i in range(5)
    ]
    events.extend(
        make_event(70 + i * 10, user="alice", src_ip="203.0.113.61")
        for i in range(3)
    )

    findings = evaluate(events, _rules())
    brute = [finding for finding in findings if finding.rule_id == "ssh_bruteforce"]
    account = [finding for finding in findings if finding.rule_id == "repeated_failures_same_account"]
    baseline = [finding for finding in findings if finding.rule_id == "single_failed_login"]

    assert len(brute) == 1
    assert brute[0].event_count == 5
    assert len(account) == 1
    assert account[0].event_count == 8
    assert baseline == []


@pytest.mark.parametrize("missing_source", [None, ""])
def test_missing_source_ip_skips_source_group_but_keeps_baseline(missing_source):
    events = [
        make_event(i, user="alice", src_ip=missing_source)
        for i in range(6)
    ]

    findings = evaluate(events, _rules())
    assert not any(f.rule_id == "ssh_bruteforce" for f in findings)
    baseline = [f for f in findings if f.rule_id == "single_failed_login"]
    assert len(baseline) == 6
    assert all(f.event_count == 1 for f in baseline)


@pytest.mark.parametrize("missing_user", [None, ""])
def test_missing_username_skips_account_group_but_keeps_baseline(missing_user):
    events = [
        make_event(i, user=missing_user, src_ip=f"203.0.113.{70 + i}")
        for i in range(6)
    ]

    findings = evaluate(events, _rules())
    assert not any(f.rule_id == "distributed_ssh_failures" for f in findings)
    assert not any(f.rule_id == "repeated_failures_same_account" for f in findings)
    baseline = [f for f in findings if f.rule_id == "single_failed_login"]
    assert len(baseline) == 6


def test_linux_ssh_rules_do_not_match_windows_security_events():
    events = [
        Event(
            id=str(uuid4()),
            timestamp=(BASE + timedelta(seconds=index)).isoformat(),
            source="windows_security",
            host="PC-01",
            action="login_failed",
            raw="Windows failed logon",
            user="alice",
            src_ip="203.0.113.12",
        )
        for index in range(10)
    ]
    rule_ids = {finding.rule_id for finding in evaluate(events, _rules())}
    assert not any(rule_id in {
        "ssh_bruteforce",
        "distributed_ssh_failures",
        "password_spray_from_source",
        "repeated_failures_same_account",
        "single_failed_login",
    } for rule_id in rule_ids)
    assert "windows_failed_logons_by_source_ip" in rule_ids

    
def test_windows_service_install_rule_is_present_and_scoped():
    event = Event(
        id=str(uuid4()), timestamp=BASE.isoformat(), source="windows_system",
        host="PC-01", action="service_installed", raw="EventID=7045",
    )
    findings = _findings_for("windows_service_installed", [event])
    assert len(findings) == 1
    assert findings[0].severity == "medium"


def test_windows_powershell_script_block_burst_is_low_severity():
    events = [
        Event(
            id=str(uuid4()), timestamp=(BASE + timedelta(seconds=index)).isoformat(),
            source="windows_powershell", host="PC-01",
            action="powershell_script_block", raw="EventID=4104 metadata",
        )
        for index in range(30)
    ]
    findings = _findings_for("windows_powershell_script_block_burst", events)
    assert len(findings) == 1
    assert findings[0].event_count == 30
    assert findings[0].severity == "low"



def test_windows_blocked_connection_burst_requires_thirty_events_in_one_minute():
    def event_at(offset):
        return Event(
            id=str(uuid4()),
            timestamp=(BASE + timedelta(seconds=offset)).isoformat(),
            source="windows_security",
            host="PC-01",
            action="network_connection_blocked",
            raw="EventID=5157; Protocol=TCP",
        )

    assert not _findings_for(
        "windows_blocked_connection_burst",
        [event_at(index) for index in range(29)],
    )
    findings = _findings_for(
        "windows_blocked_connection_burst",
        [event_at(index) for index in range(30)],
    )
    assert len(findings) == 1
    assert findings[0].event_count == 30
    assert findings[0].severity == "low"



def test_windows_security_and_system_log_clear_rules_have_distinct_severity():
    security = Event(
        id=str(uuid4()), timestamp=BASE.isoformat(), source="windows_security",
        host="PC-01", action="log_cleared", raw="EventID=1102; Channel=Security",
    )
    system = Event(
        id=str(uuid4()), timestamp=BASE.isoformat(), source="windows_system",
        host="PC-01", action="log_cleared", raw="EventID=104; Channel=System",
    )
    security_findings = _findings_for("windows_security_log_cleared", [security, system])
    system_findings = _findings_for("windows_system_log_cleared", [security, system])
    assert len(security_findings) == 1
    assert security_findings[0].severity == "high"
    assert len(system_findings) == 1
    assert system_findings[0].severity == "medium"
