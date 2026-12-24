"""Parser für Syslog-/SSH-, sudo- und useradd-Zeilen in kanonische Events."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Iterable

from .schema import Event, EventAction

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
    """Wandelt RFC3164-Zeit ohne Jahr in ISO-8601 UTC um.

    Die Jahreszuordnung ist eine Heuristik für aktuelle Logs: Ein Monat, der
    später als der aktuelle Monat liegt, wird dem Vorjahr zugeordnet.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now muss zeitzonenbewusst sein")
    month = MONTHS[month_str]
    year = current.year - 1 if month > current.month else current.year
    hour, minute, second = (int(part) for part in time_str.split(":"))
    parsed = datetime(year, month, int(day_str), hour, minute, second, tzinfo=timezone.utc)
    return parsed.isoformat(timespec="seconds")


def _unknown_event(raw: str, source: str) -> Event:
    return Event(
        id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source=source,
        host="unknown",
        action=EventAction.UNKNOWN.value,
        raw=raw,
    )


def parse_line(line: str, source: str = "ssh") -> Event:
    """Parst eine auth.log-Zeile; unbekannte/unparsebare Zeilen erhalten unknown."""
    raw = line.rstrip("\r\n")
    match = SYSLOG_RE.fullmatch(raw)
    if not match:
        return _unknown_event(raw, source)

    timestamp = _parse_timestamp(match["month"], match["day"], match["time"])
    host = match["host"]
    program = match["program"]
    message = match["message"]
    user = None
    src_ip = None
    action = EventAction.UNKNOWN

    if program in {"sshd", "sshd-session"}:
        failed = _FAILED_RE.fullmatch(message)
        accepted = _ACCEPTED_RE.fullmatch(message)
        if failed:
            action = EventAction.LOGIN_FAILED
            user, src_ip = failed["user"], failed["ip"]
        elif accepted:
            action = EventAction.LOGIN_SUCCESS
            user, src_ip = accepted["user"], accepted["ip"]
    elif program == "sudo":
        sudo = _SUDO_RE.fullmatch(message)
        if sudo:
            action = EventAction.SUDO_COMMAND
            user = sudo["user"]
    elif program == "useradd":
        added = _USERADD_RE.fullmatch(message)
        if added:
            action = EventAction.USER_ADDED
            user = added["user"]

    return Event(
        id=str(uuid.uuid4()),
        timestamp=timestamp,
        source=source,
        host=host,
        action=action.value,
        raw=raw,
        user=user,
        src_ip=src_ip,
    )


def parse_lines(lines: Iterable[str], source: str = "ssh") -> list[Event]:
    """Parst alle nicht-leeren Zeilen eines Iterables."""
    return [parse_line(line, source=source) for line in lines if line.strip()]
