"""Bounded Windows Event Log reader and XML normalizer.

The adapter uses the Windows-inbox wevtutil.exe command and never invokes a shell.
Only Security and System channels and a small set of authentication/account events
are mapped in this first Windows MVP.
"""
from __future__ import annotations

import ipaddress
import ntpath
import os
import re
import subprocess
import uuid
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from normalizer.schema import Event, EventAction, MAX_LOG_LINE_LENGTH

POWERSHELL_CHANNELS = {
    "Microsoft-Windows-PowerShell/Operational",
    "PowerShellCore/Operational",
}
ALLOWED_CHANNELS = {"Security", "System", *POWERSHELL_CHANNELS}
MAX_BATCH_RECORDS = 500
MAX_POWERSHELL_BATCH_RECORDS = 20
MAX_XML_OUTPUT_BYTES = 32 * 1024 * 1024
COMMAND_TIMEOUT_SECONDS = 30
_TRUNCATION_MARKER = "...[truncated]"
_CHANNEL_SOURCES = {
    "Security": "windows_security",
    "System": "windows_system",
    "Microsoft-Windows-PowerShell/Operational": "windows_powershell",
    "PowerShellCore/Operational": "windows_powershell",
}
_SUPPORTED_IDS = {
    "Security": {4624, 4625, 4720, 1102, 4688, 4697, 5157},
    "System": {104, 7045},
    "Microsoft-Windows-PowerShell/Operational": {4104},
    "PowerShellCore/Operational": {4104},
}
_ACTIONS = {
    ("Security", 4624): EventAction.LOGIN_SUCCESS.value,
    ("Security", 4625): EventAction.LOGIN_FAILED.value,
    ("Security", 4720): EventAction.USER_ADDED.value,
    ("Security", 1102): EventAction.LOG_CLEARED.value,
    ("Security", 4688): EventAction.PROCESS_START.value,
    ("Security", 4697): EventAction.SERVICE_INSTALLED.value,
    ("Security", 5157): EventAction.NETWORK_CONNECTION_BLOCKED.value,
    ("System", 104): EventAction.LOG_CLEARED.value,
    ("System", 7045): EventAction.SERVICE_INSTALLED.value,
    ("Microsoft-Windows-PowerShell/Operational", 4104): EventAction.POWERSHELL_SCRIPT_BLOCK.value,
    ("PowerShellCore/Operational", 4104): EventAction.POWERSHELL_SCRIPT_BLOCK.value,
}


class WindowsEventLogError(RuntimeError):
    """A Windows Event Log query or record could not be read safely."""


@dataclass(frozen=True)
class WindowsEventRecord:
    record_id: int
    xml: str


def validate_channel(channel: str) -> str:
    if not isinstance(channel, str) or channel not in ALLOWED_CHANNELS:
        raise ValueError(
            f"channel must be one of {', '.join(sorted(ALLOWED_CHANNELS))}"
        )
    return channel


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first_element(root: ET.Element, name: str) -> ET.Element | None:
    return next((item for item in root.iter() if _local_name(item.tag) == name), None)


def _data_fields(root: ET.Element) -> dict[str, str]:
    result: dict[str, str] = {}
    event_data = _first_element(root, "EventData")
    if event_data is None:
        return result
    for item in list(event_data):
        name = item.attrib.get("Name")
        if name:
            result[name] = item.text or ""
    return result


def _safe_user(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or candidate in {"-", "NULL"} or len(candidate) > 256:
        return None
    if any(unicodedata.category(char).startswith("C") for char in candidate):
        return None
    return candidate


def _safe_text(value: str | None, *, max_length: int = 256) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > max_length:
        return None
    if any(unicodedata.category(char).startswith("C") for char in candidate):
        return None
    return candidate


def _safe_process_basename(value: str | None) -> str | None:
    candidate = _safe_text(value, max_length=1024)
    if candidate is None:
        return None
    basename = ntpath.basename(candidate.strip(chr(34)).replace("/", chr(92)))
    return _safe_text(basename, max_length=128)


def _safe_number(value: str | None) -> str | None:
    candidate = _safe_text(value, max_length=12)
    return candidate if candidate is not None and candidate.isdigit() else None


def _safe_port(value: str | None) -> str | None:
    candidate = _safe_number(value)
    if candidate is None:
        return None
    port = int(candidate)
    return candidate if 0 <= port <= 65535 else None


def _safe_ip(value: str | None) -> str | None:
    if not value or value in {"-", "::", "0.0.0.0"}:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def parse_event_xml(
    xml_text: str,
    channel: str,
    *,
    include_blocked_network_events: bool = False,
) -> tuple[int, Event | None]:
    """Parse one Windows Event XML document into the unchanged shared Event contract.

    Unmapped event IDs return None but are still consumed by the caller's cursor.
    """
    validate_channel(channel)
    if not isinstance(include_blocked_network_events, bool):
        raise ValueError("include_blocked_network_events must be a boolean")
    if not isinstance(xml_text, str):
        raise TypeError("xml_text must be a string")
    if not xml_text or len(xml_text.encode("utf-8", errors="replace")) > MAX_XML_OUTPUT_BYTES:
        raise WindowsEventLogError("Windows Event XML is empty or exceeds the size limit")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise WindowsEventLogError("Windows Event XML is malformed") from exc
    if _local_name(root.tag) != "Event":
        raise WindowsEventLogError("Windows Event XML root must be Event")

    event_id_node = _first_element(root, "EventID")
    record_id_node = _first_element(root, "EventRecordID")
    time_node = _first_element(root, "TimeCreated")
    computer_node = _first_element(root, "Computer")
    if event_id_node is None or record_id_node is None or time_node is None:
        raise WindowsEventLogError("Windows Event XML is missing required System fields")
    try:
        numeric_event_id = int((event_id_node.text or "").strip())
        record_id = int((record_id_node.text or "").strip())
    except ValueError as exc:
        raise WindowsEventLogError("Windows Event ID and Record ID must be integers") from exc
    if record_id < 1:
        raise WindowsEventLogError("Windows EventRecordID must be positive")

    if numeric_event_id not in _SUPPORTED_IDS[channel]:
        return record_id, None
    if numeric_event_id == 5157 and not include_blocked_network_events:
        return record_id, None

    system_time = time_node.attrib.get("SystemTime")
    try:
        timestamp = datetime.fromisoformat(
            (system_time or "").replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise WindowsEventLogError("Windows TimeCreated/SystemTime is invalid") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise WindowsEventLogError("Windows TimeCreated/SystemTime must include a timezone")

    host = (computer_node.text or "").strip() if computer_node is not None else ""
    if (
        not host or len(host) > 253
        or any(unicodedata.category(char).startswith("C") for char in host)
    ):
        host = "unknown"

    source = _CHANNEL_SOURCES[channel]
    raw = xml_text
    action = _ACTIONS[(channel, numeric_event_id)]
    data = _data_fields(root)
    user = None
    src_ip = None

    if numeric_event_id in {4624, 4625}:
        user = _safe_user(data.get("TargetUserName") or data.get("SubjectUserName"))
        src_ip = _safe_ip(data.get("IpAddress"))
    elif numeric_event_id == 4720:
        user = _safe_user(data.get("TargetUserName"))
    elif numeric_event_id in {1102, 104}:
        # Keep log-clear evidence useful without retaining actor/domain or backup-path data.
        log_name = "Security" if numeric_event_id == 1102 else "System"
        raw = f"EventID={numeric_event_id}; Channel={log_name}"
    elif numeric_event_id == 4688:
        user = _safe_user(data.get("SubjectUserName"))
        process_name = _safe_process_basename(data.get("NewProcessName")) or "unknown"
        parent_name = (
            _safe_process_basename(data.get("ParentProcessName") or data.get("CreatorProcessName"))
            or "unknown"
        )
        if process_name.casefold() in {"powershell.exe", "pwsh.exe"}:
            action = EventAction.POWERSHELL_PROCESS_START.value
        # CommandLine is deliberately not retained: it can contain tokens or personal data.
        raw = f"EventID=4688; Process={process_name}; Parent={parent_name}"
    elif numeric_event_id in {4697, 7045}:
        if numeric_event_id == 4697:
            user = _safe_user(data.get("SubjectUserName"))
        service_name = _safe_text(data.get("ServiceName"), max_length=256) or "unknown"
        start_type = _safe_text(data.get("StartType"), max_length=32) or "unknown"
        raw = f"EventID={numeric_event_id}; ServiceName={service_name}; StartType={start_type}"
        # ImagePath and service command arguments are intentionally not retained.
    elif numeric_event_id == 4104:
        script_block_id = _safe_text(data.get("ScriptBlockId"), max_length=64) or "unknown"
        message_number = _safe_number(data.get("MessageNumber")) or "?"
        message_total = _safe_number(data.get("MessageTotal")) or "?"
        script_text = data.get("ScriptBlockText") or ""
        # ScriptBlockText may include credentials or personal data; store metadata only.
        raw = (
            f"EventID=4104; ScriptBlockId={script_block_id}; "
            f"Fragment={message_number}/{message_total}; ScriptChars={len(script_text)}"
        )
    elif numeric_event_id == 5157:
        direction_value = _safe_text(data.get("Direction"), max_length=32) or "unknown"
        direction = {
            "%%14592": "Inbound",
            "%%14593": "Outbound",
            "%%14594": "Loopback",
        }.get(direction_value, direction_value)
        application = _safe_process_basename(data.get("Application")) or "unknown"
        source_address = _safe_ip(data.get("SourceAddress"))
        destination_address = _safe_ip(data.get("DestAddress"))
        source_port = _safe_port(data.get("SourcePort")) or "?"
        destination_port = _safe_port(data.get("DestPort")) or "?"
        protocol_value = _safe_number(data.get("Protocol")) or "unknown"
        protocol = {"1": "ICMP", "6": "TCP", "17": "UDP"}.get(
            protocol_value, protocol_value
        )
        source_address_text = source_address if source_address is not None else "unknown"
        destination_address_text = (
            destination_address if destination_address is not None else "unknown"
        )
        # Store endpoint metadata and executable basename only, never the full path or PID.
        raw = (
            f"EventID=5157; Direction={direction}; Protocol={protocol}; "
            f"Application={application}; "
            f"Source={source_address_text}:{source_port}; "
            f"Destination={destination_address_text}:{destination_port}"
        )
        src_ip = source_address

    if len(raw) > MAX_LOG_LINE_LENGTH:
        raw = raw[: MAX_LOG_LINE_LENGTH - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER
        action = EventAction.UNKNOWN.value
        user = None
        src_ip = None

    event = Event(
        id=str(uuid.uuid4()),
        timestamp=timestamp.isoformat(),
        source=source,
        host=host,
        action=action,
        raw=raw,
        user=user,
        src_ip=src_ip,
    )
    try:
        event.validate()
    except ValueError as exc:
        raise WindowsEventLogError("Normalized Windows Event failed the shared Event contract") from exc
    return record_id, event


def parse_event_records_output(
    output: str,
    *,
    after_record_id: int | None = None,
) -> list[WindowsEventRecord]:
    """Parse concatenated wevtutil XML and return records in record-ID order."""
    if not isinstance(output, str):
        raise TypeError("wevtutil output must be a string")
    if len(output.encode("utf-8", errors="replace")) > MAX_XML_OUTPUT_BYTES:
        raise WindowsEventLogError("wevtutil output exceeds the configured byte limit")
    cleaned = re.sub(r"<\?xml[^?]*\?>", "", output.lstrip("\ufeff"), flags=re.IGNORECASE).strip()
    if not cleaned:
        return []
    try:
        root = ET.fromstring(cleaned)
        elements = [root] if _local_name(root.tag) == "Event" else [
            item for item in root.iter() if _local_name(item.tag) == "Event"
        ]
    except ET.ParseError:
        try:
            root = ET.fromstring(f"<Events>{cleaned}</Events>")
        except ET.ParseError as exc:
            raise WindowsEventLogError("wevtutil returned malformed XML") from exc
        elements = [item for item in root if _local_name(item.tag) == "Event"]

    records: dict[int, WindowsEventRecord] = {}
    for element in elements:
        record_node = _first_element(element, "EventRecordID")
        try:
            record_id = int((record_node.text or "").strip()) if record_node is not None else 0
        except ValueError as exc:
            raise WindowsEventLogError("wevtutil returned an invalid EventRecordID") from exc
        if record_id < 1:
            raise WindowsEventLogError("wevtutil record is missing a positive EventRecordID")
        if after_record_id is not None and record_id <= after_record_id:
            continue
        event_xml = ET.tostring(element, encoding="unicode")
        previous = records.get(record_id)
        if previous is not None and previous.xml != event_xml:
            raise WindowsEventLogError(f"conflicting XML for EventRecordID {record_id}")
        records[record_id] = WindowsEventRecord(record_id=record_id, xml=event_xml)
    return [records[key] for key in sorted(records)]


def query_event_records(
    channel: str,
    *,
    after_record_id: int | None,
    limit: int = 100,
    executable: str = "wevtutil.exe",
    runner: Callable[..., Any] | None = None,
) -> list[WindowsEventRecord]:
    """Read a bounded batch from a local Windows channel.

    On first use, the newest limit records are selected. Later reads use an
    XPath EventRecordID lower bound and chronological order.
    """
    validate_channel(channel)
    if (
        isinstance(limit, bool) or not isinstance(limit, int)
        or not 1 <= limit <= MAX_BATCH_RECORDS
    ):
        raise ValueError(f"limit must be between 1 and {MAX_BATCH_RECORDS}")
    if after_record_id is not None and (
        isinstance(after_record_id, bool)
        or not isinstance(after_record_id, int)
        or after_record_id < 0
    ):
        raise ValueError("after_record_id must be a non-negative integer or None")
    if os.name != "nt" and runner is None:
        raise WindowsEventLogError("Windows Event Log collection is only available on Windows")
    if channel in POWERSHELL_CHANNELS:
        limit = min(limit, MAX_POWERSHELL_BATCH_RECORDS)

    command = [executable, "qe", channel]
    if after_record_id is None:
        command.append("/rd:true")
    else:
        command.extend([
            f"/q:*[System[EventRecordID > {after_record_id}]]",
            "/rd:false",
        ])
    command.extend([f"/c:{limit}", "/f:xml"])
    execute = runner or subprocess.run
    try:
        completed = execute(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WindowsEventLogError(
            f"Could not run wevtutil for channel {channel!r} ({type(exc).__name__})"
        ) from exc
    if completed.returncode != 0:
        error_text = (completed.stderr or "").strip().replace("\r", " ").replace("\n", " ")
        raise WindowsEventLogError(
            f"wevtutil query failed for {channel!r} (exit={completed.returncode}): "
            f"{error_text[:400]}"
        )
    return parse_event_records_output(
        completed.stdout or "",
        after_record_id=after_record_id,
    )
