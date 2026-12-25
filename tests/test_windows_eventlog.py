"""Windows Event Log XML parsing and bounded wevtutil query tests."""
from __future__ import annotations

import os
from subprocess import CompletedProcess

import pytest

from collector.windows_eventlog import (
    WindowsEventLogError,
    WindowsEventRecord,
    parse_event_records_output,
    parse_event_xml,
    query_event_records,
)

_NS = "http://schemas.microsoft.com/win/2004/08/events/event"


def _xml(event_id: int, record_id: int, *, data=None, computer="PC-01", timestamp="2026-12-25T10:00:00.000Z") -> str:
    values = "".join(
        f'<Data Name="{name}">{value}</Data>' for name, value in (data or {}).items()
    )
    return (
        f'<Event xmlns="{_NS}"><System><Provider Name="Microsoft-Windows-Security-Auditing"/>'
        f'<EventID>{event_id}</EventID><EventRecordID>{record_id}</EventRecordID>'
        f'<TimeCreated SystemTime="{timestamp}"/><Computer>{computer}</Computer></System>'
        f'<EventData>{values}</EventData></Event>'
    )


def test_security_login_failure_normalizes_user_ip_and_utc():
    record_id, event = parse_event_xml(
        _xml(4625, 10, data={"TargetUserName": "alice", "IpAddress": "203.0.113.7"}),
        "Security",
    )
    assert record_id == 10
    assert event is not None
    assert event.source == "windows_security"
    assert event.action == "login_failed"
    assert event.user == "alice"
    assert event.src_ip == "203.0.113.7"
    assert event.timestamp == "2026-12-25T10:00:00+00:00"


def test_security_success_and_account_creation_are_mapped():
    _, success = parse_event_xml(
        _xml(4624, 11, data={"TargetUserName": "alice", "IpAddress": "-"}), "Security"
    )
    _, added = parse_event_xml(
        _xml(4720, 12, data={"TargetUserName": "new-user"}), "Security"
    )
    assert success is not None and success.action == "login_success"
    assert success.src_ip is None
    assert added is not None and added.action == "user_added"
    assert added.user == "new-user"


def test_security_and_system_log_clear_events_are_stored_as_unknown():
    _, security_clear = parse_event_xml(_xml(1102, 13), "Security")
    _, system_clear = parse_event_xml(_xml(104, 14), "System")
    assert security_clear is not None and security_clear.action == "unknown"
    assert system_clear is not None and system_clear.action == "unknown"


def test_unmapped_event_id_is_consumed_but_not_normalized():
    record_id, event = parse_event_xml(_xml(4688, 15), "Security")
    assert record_id == 15
    assert event is None


def test_malformed_time_or_xml_fails_closed():
    with pytest.raises(WindowsEventLogError):
        parse_event_xml("<Event>", "Security")
    with pytest.raises(WindowsEventLogError):
        parse_event_xml(_xml(4624, 1, timestamp="2026-12-25T10:00:00"), "Security")


def test_invalid_ip_is_not_classified_as_a_source_ip():
    _, event = parse_event_xml(
        _xml(4625, 1, data={"TargetUserName": "alice", "IpAddress": "999.1.1.1"}),
        "Security",
    )
    assert event is not None
    assert event.src_ip is None
    assert event.action == "login_failed"


def test_oversized_xml_is_bounded_and_not_classified():
    large = _xml(4625, 3, data={"TargetUserName": "alice", "IpAddress": "203.0.113.1"}) + (" " * 70_000)
    _, event = parse_event_xml(large, "Security")
    assert event is not None
    assert len(event.raw) == 65_536
    assert event.raw.endswith("...[truncated]")
    assert event.action == "unknown"
    assert event.user is None
    assert event.src_ip is None


def test_parse_wevtutil_multiple_xml_documents_and_filter_cursor():
    output = (
        '<?xml version="1.0"?>'
        + _xml(4625, 8)
        + '<?xml version="1.0"?>'
        + _xml(4624, 10)
        + _xml(4624, 9)
    )
    records = parse_event_records_output(output, after_record_id=8)
    assert [item.record_id for item in records] == [9, 10]


def test_parse_wevtutil_empty_output():
    assert parse_event_records_output("") == []


def test_query_uses_allowlisted_channel_without_shell():
    captured = {}

    def fake_runner(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return CompletedProcess(command, 0, stdout=_xml(4625, 22), stderr="")

    records = query_event_records(
        "Security", after_record_id=20, limit=30, runner=fake_runner
    )
    assert len(records) == 1
    assert records[0].record_id == 22
    assert captured["command"][0] == "wevtutil.exe"
    assert "/q:*[System[EventRecordID > 20]]" in captured["command"]
    assert captured["kwargs"]["timeout"] == 30
    assert "shell" not in captured["kwargs"]
    assert not any(token == "&&" for token in captured["command"])


def test_query_rejects_bad_channels_and_failed_processes():
    with pytest.raises(ValueError):
        query_event_records("Security & whoami", after_record_id=0, runner=lambda *a, **k: None)

    def fail(command, **kwargs):
        return CompletedProcess(command, 5, stdout="", stderr="Access is denied")

    with pytest.raises(WindowsEventLogError, match="Access is denied"):
        query_event_records("Security", after_record_id=0, runner=fail)


@pytest.mark.skipif(os.name != "nt", reason="requires the Windows Event Log service")
def test_live_system_channel_can_be_queried_on_windows():
    records = query_event_records("System", after_record_id=None, limit=1)
    assert records
    assert records[-1].record_id > 0


def test_control_and_format_characters_are_not_used_as_user_identity():
    _, event = parse_event_xml(
        _xml(4625, 25, data={"TargetUserName": "ali\u200bce", "IpAddress": "203.0.113.4"}),
        "Security",
    )
    assert event is not None
    assert event.action == "login_failed"
    assert event.user is None
