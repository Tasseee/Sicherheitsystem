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


def test_security_and_system_log_clear_events_are_classified_and_minimized():
    _, security_clear = parse_event_xml(
        _xml(1102, 13, data={
            "SubjectUserName": "admin-user",
            "SubjectDomainName": "PRIVATE-DOMAIN",
        }),
        "Security",
    )
    _, system_clear = parse_event_xml(
        _xml(104, 14, data={
            "Channel": "System",
            "BackupPath": r"C:\\private\\backup\\logs.evtx",
        }),
        "System",
    )
    assert security_clear is not None and security_clear.action == "log_cleared"
    assert security_clear.raw == "EventID=1102; Channel=Security"
    assert security_clear.user is None
    assert "PRIVATE-DOMAIN" not in security_clear.raw
    assert system_clear is not None and system_clear.action == "log_cleared"
    assert system_clear.raw == "EventID=104; Channel=System"
    assert "BackupPath" not in system_clear.raw
    assert "private" not in system_clear.raw.lower()


def test_unmapped_event_id_is_consumed_but_not_normalized():
    record_id, event = parse_event_xml(_xml(6000, 15), "Security")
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

    
def test_process_creation_event_stores_names_but_not_command_line():
    _, event = parse_event_xml(
        _xml(4688, 31, data={
            "SubjectUserName": "alice",
            "NewProcessName": r"C:\Windows\System32\powershell.exe",
            "ParentProcessName": r"C:\Windows\explorer.exe",
            "CommandLine": "powershell.exe -Token VERY_SECRET_VALUE",
        }),
        "Security",
    )
    assert event is not None
    assert event.source == "windows_security"
    assert event.action == "powershell_process_start"
    assert event.user == "alice"
    assert "powershell.exe" in event.raw
    assert "explorer.exe" in event.raw
    assert "VERY_SECRET_VALUE" not in event.raw
    assert "CommandLine" not in event.raw


def test_non_powershell_process_creation_is_normalized():
    _, event = parse_event_xml(
        _xml(4688, 32, data={
            "SubjectUserName": "alice",
            "NewProcessName": r"C:\Windows\System32\notepad.exe",
            "ParentProcessName": r"C:\Windows\explorer.exe",
        }),
        "Security",
    )
    assert event is not None
    assert event.action == "process_start"
    assert "notepad.exe" in event.raw


def test_service_install_event_stores_metadata_only():
    _, event = parse_event_xml(
        _xml(7045, 33, data={
            "ServiceName": "ExampleService",
            "StartType": "auto start",
            "ImagePath": r"C:\Program Files\Example\svc.exe --password VERY_SECRET_VALUE",
            "AccountName": "LocalSystem",
        }),
        "System",
    )
    assert event is not None
    assert event.source == "windows_system"
    assert event.action == "service_installed"
    assert "ExampleService" in event.raw
    assert "VERY_SECRET_VALUE" not in event.raw
    assert "ImagePath" not in event.raw


def test_powershell_script_block_stores_metadata_not_script_text():
    secret_script = "$token = 'VERY_SECRET_VALUE'; Invoke-Something"
    _, event = parse_event_xml(
        _xml(4104, 34, data={
            "ScriptBlockId": "12345678-1234-1234-1234-123456789012",
            "MessageNumber": "1",
            "MessageTotal": "1",
            "ScriptBlockText": secret_script,
        }),
        "Microsoft-Windows-PowerShell/Operational",
    )
    assert event is not None
    assert event.source == "windows_powershell"
    assert event.action == "powershell_script_block"
    assert f"ScriptChars={len(secret_script)}" in event.raw
    assert "VERY_SECRET_VALUE" not in event.raw
    assert "Invoke-Something" not in event.raw


def test_powershell_core_channel_uses_same_normalized_source():
    _, event = parse_event_xml(
        _xml(4104, 35, data={"ScriptBlockId": "block-1", "ScriptBlockText": "Write-Output ok"}),
        "PowerShellCore/Operational",
    )
    assert event is not None
    assert event.source == "windows_powershell"


def test_powershell_query_batch_is_capped():
    from subprocess import CompletedProcess

    captured = {}
    def fake_runner(command, **kwargs):
        captured["command"] = command
        return CompletedProcess(command, 0, stdout="", stderr="")

    query_event_records(
        "Microsoft-Windows-PowerShell/Operational",
        after_record_id=0,
        limit=100,
        runner=fake_runner,
    )
    assert "/c:20" in captured["command"]



def test_blocked_connection_event_is_ignored_by_default():
    _, event = parse_event_xml(
        _xml(5157, 40, data={
            "ProcessID": "4556",
            "Application": r"\device\harddiskvolume2\documents\listener.exe",
            "Direction": "%%14592",
            "SourceAddress": "10.0.0.10",
            "SourcePort": "3333",
            "DestAddress": "10.0.0.100",
            "DestPort": "49218",
            "Protocol": "6",
            "FilterRTID": "110398",
        }),
        "Security",
    )
    assert event is None


def test_blocked_connection_event_requires_opt_in_and_stores_minimal_metadata():
    data = {
        "ProcessID": "4556",
        "Application": r"\device\harddiskvolume2\documents\listener.exe",
        "Direction": "%%14593",
        "SourceAddress": "10.0.0.10",
        "SourcePort": "3333",
        "DestAddress": "10.0.0.100",
        "DestPort": "49218",
        "Protocol": "6",
        "FilterRTID": "110398",
    }
    _, event = parse_event_xml(
        _xml(5157, 41, data=data),
        "Security",
        include_blocked_network_events=True,
    )
    assert event is not None
    assert event.source == "windows_security"
    assert event.action == "network_connection_blocked"
    assert event.src_ip == "10.0.0.10"
    assert "Direction=Outbound" in event.raw
    assert "Protocol=TCP" in event.raw
    assert "Application=listener.exe" in event.raw
    assert "Source=10.0.0.10:3333" in event.raw
    assert "Destination=10.0.0.100:49218" in event.raw
    assert "harddiskvolume2" not in event.raw
    assert "ProcessID" not in event.raw
    assert "FilterRTID" not in event.raw


def test_blocked_connection_event_rejects_non_boolean_opt_in():
    with pytest.raises(ValueError, match="must be a boolean"):
        parse_event_xml(
            _xml(5157, 42, data={"Protocol": "6"}),
            "Security",
            include_blocked_network_events=1,
        )



def test_successful_connection_event_is_never_collected():
    _, event = parse_event_xml(
        _xml(5156, 43, data={
            "Application": r"C:\Windows\System32\example.exe",
            "Direction": "Outbound",
            "SourceAddress": "192.0.2.10",
            "SourcePort": "54000",
            "DestAddress": "198.51.100.20",
            "DestPort": "443",
            "Protocol": "6",
        }),
        "Security",
        include_blocked_network_events=True,
    )
    assert event is None
