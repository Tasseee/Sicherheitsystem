"""Parser für Syslog-/SSH-, sudo- und useradd-Zeilen in kanonische Events.

RFC3164 enthält weder Jahr noch Zeitzone. Der Parser verwendet deshalb eine
explizite UTC-Heuristik und verwirft ungültige Kalenderwerte als unknown-Event.
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Iterable

from .schema import Event, EventAction

# Harte Obergrenze für Eingabe und gespeicherten Rohtext (Zeichen, nicht Bytes).
MAX_LOG_LINE_LENGTH = 65_536
_TRUNCATION_MARKER = "...[truncated]"
MAX_USERNAME_LENGTH = 256
MAX_HOST_LENGTH = 253

SYSLOG_RE = re.compile(
    r"^(?P<month>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})\s+"
    r"(?P<time>\d{2}:\d{2}:\d{2})\s+(?P<host>\S+)\s+"
    r"(?P<program>[^\s:\[]+)(?:\[(?P<pid>\d+)\])?:\s+(?P<message>.*)$"
)

MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}

_SSH_TAIL = r" from (?P<ip>\S+) port (?P<port>\d+)(?: ssh2)?(?: \[preauth\])?"
_FAILED_RE = re.compile(
    r"^(?:Failed (?:password|publickey) for (?:invalid user )?|Invalid user )"
    r"(?P<user>\S+)" + _SSH_TAIL + r"$"
)
_ACCEPTED_RE = re.compile(
    r"^Accepted (?:password|publickey|keyboard-interactive/pam) for "
    r"(?P<user>\S+)" + _SSH_TAIL + r"$"
)
_SUDO_RE = re.compile(r"^(?P<user>\S+)\s*:\s*.*?\bCOMMAND=(?P<cmd>.*)$")
_USERADD_RE = re.compile(r"^new user:\s*name=(?P<user>[^,\s]+)(?:,.*)?$")


def _parse_timestamp(month_str: str, day_str: str, time_str: str, *, now: datetime | None = None) -> str:
    """Wandelt RFC3164-Zeit ohne Jahr in ISO-8601 UTC um."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now muss zeitzonenbewusst sein")
    try:
        month = MONTHS[month_str]
        hour, minute, second = (int(part) for part in time_str.split(":"))
        year = current.year - 1 if month > current.month else current.year
        parsed = datetime(year, month, int(day_str), hour, minute, second, tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("ungültiger RFC3164-Zeitstempel") from exc
    return parsed.isoformat(timespec="seconds")


def _bounded_raw(raw: str) -> str:
    if len(raw) <= MAX_LOG_LINE_LENGTH:
        return raw
    return raw[: MAX_LOG_LINE_LENGTH - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER


def _unknown_event(raw: str, source: str) -> Event:
    return Event(
        id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source=source,
        host="unknown",
        action=EventAction.UNKNOWN.value,
        raw=_bounded_raw(raw),
    )


def _safe_identifier(value: str, *, max_length: int) -> bool:
    """Reject empty, oversized and Unicode control/format/surrogate identifiers."""
    return bool(value) and len(value) <= max_length and not any(
        unicodedata.category(char).startswith("C") for char in value
    )


def _valid_ssh_origin(ip: str, port: str) -> bool:
    try:
        ipaddress.ip_address(ip)
        port_number = int(port)
    except (ValueError, TypeError):
        return False
    return 1 <= port_number <= 65535


def parse_line(line: str, source: str = "ssh") -> Event:
    """Parst eine auth.log-Zeile; unbekannte/unparsebare Zeilen erhalten unknown.

    Eingaben über 64 Ki Zeichen und fehlerhafte Felder werden kontrolliert als
    unknown repräsentiert. Der Rohtext solcher übergroßen Zeilen wird markiert
    und auf die vereinbarte Grenze gekürzt.
    """
    if not isinstance(line, str):
        raise TypeError("line muss ein String sein")
    if not isinstance(source, str) or not source:
        raise ValueError("source muss ein nicht-leerer String sein")
    raw = line.rstrip("\r\n")
    if len(raw) > MAX_LOG_LINE_LENGTH:
        return _unknown_event(raw, source)

    match = SYSLOG_RE.fullmatch(raw)
    if not match:
        return _unknown_event(raw, source)

    try:
        timestamp = _parse_timestamp(match["month"], match["day"], match["time"])
    except ValueError:
        return _unknown_event(raw, source)

    host = match["host"]
    program = match["program"]
    message = match["message"]
    if not _safe_identifier(host, max_length=MAX_HOST_LENGTH):
        return _unknown_event(raw, source)

    user = None
    src_ip = None
    action = EventAction.UNKNOWN

    if program in {"sshd", "sshd-session"}:
        failed = _FAILED_RE.fullmatch(message)
        accepted = _ACCEPTED_RE.fullmatch(message)
        parsed = failed or accepted
        if parsed:
            candidate_user = parsed["user"]
            if not _safe_identifier(candidate_user, max_length=MAX_USERNAME_LENGTH):
                return _unknown_event(raw, source)
            if not _valid_ssh_origin(parsed["ip"], parsed["port"]):
                return _unknown_event(raw, source)
            action = EventAction.LOGIN_FAILED if failed else EventAction.LOGIN_SUCCESS
            user, src_ip = candidate_user, parsed["ip"]
    elif program == "sudo":
        sudo = _SUDO_RE.fullmatch(message)
        if sudo:
            candidate_user = sudo["user"]
            if not _safe_identifier(candidate_user, max_length=MAX_USERNAME_LENGTH):
                return _unknown_event(raw, source)
            action = EventAction.SUDO_COMMAND
            user = candidate_user
    elif program == "useradd":
        added = _USERADD_RE.fullmatch(message)
        if added:
            candidate_user = added["user"]
            if not _safe_identifier(candidate_user, max_length=MAX_USERNAME_LENGTH):
                return _unknown_event(raw, source)
            action = EventAction.USER_ADDED
            user = candidate_user

    return Event(
        id=str(uuid.uuid4()), timestamp=timestamp, source=source, host=host,
        action=action.value, raw=raw, user=user, src_ip=src_ip,
    )


def parse_lines(lines: Iterable[str], source: str = "ssh") -> list[Event]:
    """Parst alle nicht-leeren Zeilen eines Iterables."""
    events: list[Event] = []
    for line in lines:
        if not isinstance(line, str):
            raise TypeError("alle Logzeilen müssen Strings sein")
        if line.strip():
            events.append(parse_line(line, source=source))
    return events
