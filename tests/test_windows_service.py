"""End-to-end tests for the Windows Event Log poll service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from collector.windows_eventlog import WindowsEventRecord
from collector.windows_service import poll_once, validate_windows_config
from detectors.correlation import correlate_events
from normalizer.schema import Event
from storage import db, windows_eventlog as eventlog_storage


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "soc.db"))
    db.init_db()


def _xml(record_id: int, event_id: int, timestamp: datetime, user="alice", ip="203.0.113.8") -> str:
    from tests.test_windows_eventlog import _xml as event_xml
    return event_xml(
        event_id, record_id,
        data={"TargetUserName": user, "IpAddress": ip},
        timestamp=timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    )


def _source(source_id="security-main", channel="Security"):
    return {"source_id": source_id, "channel": channel}


def test_windows_config_validation_and_defaults():
    config = validate_windows_config({
        "sources": [{"source_id": "security-main", "channel": "Security"}]
    })
    assert config["poll_interval_seconds"] == 10
    assert config["max_batch_records"] == 100
    assert config["collect_blocked_network_events"] is False
    assert config["sources"] == [_source()]

    with pytest.raises(ValueError, match="duplicate source_id"):
        validate_windows_config({
            "sources": [
                _source(),
                {"source_id": "same-system", "channel": "System"},
                {"source_id": "same-system", "channel": "Security"},
            ]
        })
    with pytest.raises(ValueError, match="at least one Windows"):
        validate_windows_config({"sources": [{"source_id": "disabled", "channel": "System", "enabled": False}]})
    with pytest.raises(ValueError):
        validate_windows_config({"sources": [{"source_id": "bad", "channel": "Security & whoami"}]})


def test_bootstrap_persists_recent_events_and_advances_over_unmapped_records(tmp_db):
    now = datetime.now(timezone.utc)
    records = [
        WindowsEventRecord(1, _xml(1, 4625, now - timedelta(seconds=30))),
        WindowsEventRecord(2, _xml(2, 6000, now - timedelta(seconds=20))),
        WindowsEventRecord(3, _xml(3, 4625, now - timedelta(seconds=10))),
    ]

    def reader(channel, *, after_record_id, limit):
        assert channel == "Security"
        assert after_record_id is None
        return records[-limit:]

    result = poll_once([_source()], reader=reader)
    state = eventlog_storage.get_source("security-main")
    assert result["ok"] is True
    assert result["source_results"][0]["records_processed"] == 3
    assert result["source_results"][0]["events_inserted"] == 2
    assert state["last_record_id"] == 3
    assert len(db.get_recent_events(10)) == 2
    assert all(row["source"] == "windows_security" for row in db.get_recent_events(10))


def test_incremental_poll_only_reads_records_after_persisted_cursor(tmp_db):
    now = datetime.now(timezone.utc)
    first = [WindowsEventRecord(20, _xml(20, 4625, now - timedelta(seconds=50)))]
    next_batch = [WindowsEventRecord(21, _xml(21, 4625, now - timedelta(seconds=40)))]

    def first_reader(channel, *, after_record_id, limit):
        return first

    poll_once([_source()], reader=first_reader)

    def second_reader(channel, *, after_record_id, limit):
        assert after_record_id == 20
        return next_batch if after_record_id is not None else first[-1:]

    result = poll_once([_source()], reader=second_reader)
    assert result["ok"] is True
    assert eventlog_storage.get_source("security-main")["last_record_id"] == 21
    assert len(db.get_recent_events(10)) == 2


def test_empty_initial_source_is_marked_initialized(tmp_db):
    result = poll_once([_source()], reader=lambda *a, **k: [])
    state = eventlog_storage.get_source("security-main")
    assert result["ok"] is True
    assert state["initialized"] is True
    assert state["last_record_id"] == 0


def test_log_clear_with_lower_record_id_starts_new_generation(tmp_db):
    now = datetime.now(timezone.utc)
    source = _source()
    first_records = [WindowsEventRecord(900, _xml(900, 4625, now))]
    poll_once([source], reader=lambda *a, **k: first_records)
    first_state = eventlog_storage.get_source("security-main")

    def after_cursor(channel, *, after_record_id, limit):
        if after_record_id == 900:
            return []
        return [WindowsEventRecord(2, _xml(2, 4625, now + timedelta(seconds=1)))]

    result = poll_once([source], reader=after_cursor)
    next_state = eventlog_storage.get_source("security-main")
    assert result["source_results"][0]["generation_reset"] is True
    assert next_state["generation_id"] != first_state["generation_id"]
    assert next_state["last_record_id"] == 2
    assert len(db.get_recent_events(10)) == 2


def test_retention_gap_is_reported_without_discarding_available_records(tmp_db):
    now = datetime.now(timezone.utc)
    poll_once(
        [_source()],
        reader=lambda *a, **k: [WindowsEventRecord(10, _xml(10, 4625, now))],
    )
    result = poll_once(
        [_source()],
        reader=lambda *a, **k: [WindowsEventRecord(30, _xml(30, 4625, now + timedelta(seconds=1)))],
    )
    assert result["source_results"][0]["record_gap_detected"] is True
    assert result["source_results"][0]["events_inserted"] == 1


def test_five_windows_failed_logons_create_windows_scoped_finding(tmp_db):
    now = datetime.now(timezone.utc)
    records = [
        WindowsEventRecord(
            index + 1,
            _xml(index + 1, 4625, now - timedelta(seconds=50 - index * 8)),
        )
        for index in range(5)
    ]

    result = poll_once(
        [_source()],
        reader=lambda channel, *, after_record_id, limit: records[-limit:] if after_record_id is None else [],
    )
    assert result["ok"] is True
    assert result["findings_created"] >= 1
    findings = db.get_recent_findings(20)
    assert any(item["rule_id"] == "windows_failed_logons_by_source_ip" for item in findings)


def test_a_failed_source_defers_all_windows_detection(tmp_db):
    now = datetime.now(timezone.utc)
    good = [WindowsEventRecord(1, _xml(1, 4625, now))]

    def reader(channel, *, after_record_id, limit):
        if channel == "System":
            raise PermissionError("access denied")
        return good

    result = poll_once([_source(), _source("system-main", "System")], reader=reader)
    assert result["ok"] is False
    assert result["correlation_skipped"] is True
    assert db.get_recent_events(10)
    assert db.get_recent_findings(20) == []


def test_windows_source_rules_do_not_match_linux_ssh_events(tmp_db):
    now = datetime.now(timezone.utc)
    with db._get_conn() as connection:
        with connection:
            for index in range(5):
                event = Event(
                    id=f"00000000-0000-4000-8000-{index:012d}",
                    timestamp=(now - timedelta(seconds=20 - index)).isoformat(),
                    source="ssh",
                    host="PC-01",
                    action="login_failed",
                    raw="ssh failure",
                    user="alice",
                    src_ip="203.0.113.8",
                )
                connection.execute(
                    """INSERT INTO events
                       (id, timestamp, source, host, user, src_ip, action, raw, timestamp_us)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        event.id, event.timestamp, event.source, event.host, event.user,
                        event.src_ip, event.action, event.raw, db._timestamp_us(event.timestamp),
                    ),
                )
    result = poll_once([_source()], reader=lambda channel, **kwargs: [])
    assert not any(
        item["rule_id"].startswith("windows_")
        for item in db.get_recent_findings(20)
    )
    assert result["findings_created"] == 0


def test_windows_events_do_not_enter_phase9_ssh_temporal_correlation():
    now = datetime.now(timezone.utc)
    events = []
    for index in range(5):
        events.append(Event(
            id=f"10000000-0000-4000-8000-{index:012d}",
            timestamp=(now - timedelta(seconds=20 - index)).isoformat(),
            source="windows_security",
            host="PC-01",
            action="login_failed",
            raw="windows failure",
            user="alice",
            src_ip="203.0.113.8",
        ))
    events.append(Event(
        id="20000000-0000-4000-8000-000000000001",
        timestamp=now.isoformat(),
        source="windows_security",
        host="PC-01",
        action="login_success",
        raw="windows success",
        user="alice",
        src_ip="203.0.113.8",
    ))
    assert correlate_events(events, now + timedelta(seconds=1)) == []

    
def test_service_install_event_creates_windows_finding(tmp_db):
    now = datetime.now(timezone.utc)
    from tests.test_windows_eventlog import _xml as event_xml
    record = WindowsEventRecord(
        1,
        event_xml(7045, 1, data={
            "ServiceName": "ExampleService",
            "StartType": "auto start",
            "ImagePath": r"C:\Example\svc.exe",
        }, timestamp=now.isoformat().replace("+00:00", "Z")),
    )
    result = poll_once(
        [_source("system-main", "System")],
        reader=lambda channel, *, after_record_id, limit: [record] if after_record_id is None else [],
    )
    assert result["ok"] is True
    findings = db.get_recent_findings(20)
    assert any(item["rule_id"] == "windows_service_installed" for item in findings)


def test_powershell_channel_is_allowed_but_remains_opt_in(tmp_db):
    config = validate_windows_config({
        "sources": [
            {"source_id": "security-main", "channel": "Security"},
            {"source_id": "powershell-main", "channel": "Microsoft-Windows-PowerShell/Operational", "enabled": False},
        ]
    })
    assert config["sources"] == [_source()]



def test_blocked_network_events_are_opt_in_and_require_security_source():
    defaults = validate_windows_config({
        "sources": [{"source_id": "security-main", "channel": "Security"}]
    })
    assert defaults["collect_blocked_network_events"] is False

    enabled = validate_windows_config({
        "collect_blocked_network_events": True,
        "sources": [{"source_id": "security-main", "channel": "Security"}],
    })
    assert enabled["collect_blocked_network_events"] is True

    with pytest.raises(ValueError, match="require an enabled Security"):
        validate_windows_config({
            "collect_blocked_network_events": True,
            "sources": [{"source_id": "system-main", "channel": "System"}],
        })
    with pytest.raises(ValueError, match="must be a boolean"):
        validate_windows_config({
            "collect_blocked_network_events": "yes",
            "sources": [_source()],
        })


def test_blocked_connection_event_is_persisted_only_with_explicit_opt_in(tmp_db):
    from tests.test_windows_eventlog import _xml as event_xml
    record = WindowsEventRecord(
        70,
        event_xml(5157, 70, data={
            "Application": r"\device\harddiskvolume2\Windows\System32\example.exe",
            "Direction": "Outbound",
            "SourceAddress": "192.0.2.10",
            "SourcePort": "54000",
            "DestAddress": "198.51.100.20",
            "DestPort": "443",
            "Protocol": "6",
            "ProcessID": "1234",
        }, timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")),
    )

    result = poll_once(
        [_source()],
        collect_blocked_network_events=True,
        reader=lambda channel, *, after_record_id, limit: [record] if after_record_id is None else [],
    )
    assert result["ok"] is True
    assert result["source_results"][0]["events_inserted"] == 1
    stored = db.get_recent_events(10)
    assert len(stored) == 1
    assert stored[0]["action"] == "network_connection_blocked"
    assert "example.exe" in stored[0]["raw"]
    assert "harddiskvolume2" not in stored[0]["raw"]



def test_blocked_connection_burst_creates_low_severity_finding(tmp_db):
    from tests.test_windows_eventlog import _xml as event_xml

    now = datetime.now(timezone.utc)
    records = [
        WindowsEventRecord(
            index + 1,
            event_xml(
                5157,
                index + 1,
                data={
                    "Application": r"\device\harddiskvolume2\Windows\example.exe",
                    "Direction": "Outbound",
                    "SourceAddress": "192.0.2.10",
                    "SourcePort": str(50000 + index),
                    "DestAddress": "198.51.100.20",
                    "DestPort": "443",
                    "Protocol": "6",
                },
                timestamp=(now - timedelta(seconds=29 - index)).isoformat().replace("+00:00", "Z"),
            ),
        )
        for index in range(30)
    ]

    result = poll_once(
        [_source()],
        collect_blocked_network_events=True,
        reader=lambda channel, *, after_record_id, limit: records[-limit:] if after_record_id is None else [],
    )
    assert result["ok"] is True
    findings = db.get_recent_findings(20)
    match = [item for item in findings if item["rule_id"] == "windows_blocked_connection_burst"]
    assert len(match) == 1
    assert match[0]["severity"] == "low"
    assert match[0]["event_count"] == 30



def test_log_clear_events_are_persisted_minimally_and_create_findings(tmp_db):
    from tests.test_windows_eventlog import _xml as event_xml

    now = datetime.now(timezone.utc)
    records = {
        "Security": [
            WindowsEventRecord(
                501,
                event_xml(1102, 501, data={
                    "SubjectUserName": "operator",
                    "SubjectDomainName": "PRIVATE-DOMAIN",
                }, timestamp=now.isoformat().replace("+00:00", "Z")),
            )
        ],
        "System": [
            WindowsEventRecord(
                801,
                event_xml(104, 801, data={
                    "Channel": "System",
                    "BackupPath": r"C:\\private\\logs.evtx",
                }, timestamp=now.isoformat().replace("+00:00", "Z")),
            )
        ],
    }

    def reader(channel, *, after_record_id, limit):
        if after_record_id is None:
            return records[channel][-limit:]
        return []

    result = poll_once(
        [_source("security-main", "Security"), _source("system-main", "System")],
        reader=reader,
    )
    assert result["ok"] is True
    stored = db.get_recent_events(10)
    assert {item["action"] for item in stored} == {"log_cleared"}
    assert all("PRIVATE-DOMAIN" not in item["raw"] for item in stored)
    assert all("private" not in item["raw"].lower() for item in stored)

    findings = db.get_recent_findings(20)
    by_rule = {item["rule_id"]: item for item in findings}
    assert by_rule["windows_security_log_cleared"]["severity"] == "high"
    assert by_rule["windows_system_log_cleared"]["severity"] == "medium"
