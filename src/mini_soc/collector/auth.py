"""Collector für Authentifizierungs-Logs (syslog/SSH-Format)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

SYSLOG_PATTERN = re.compile(
    r'^(?P<month>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+'
    r'(?P<host>\S+)\s+(?P<program>[^\s:\[]+)(?:\[(?P<pid>\d+)\])?:\s+(?P<message>.+)$'
)

_SSH_FAILED = re.compile(
    r'Failed password for (?:invalid user )?(?P<user>\S+) from (?P<ip>\S+) port (?P<port>\d+)'
)
_SSH_ACCEPTED = re.compile(
    r'Accepted (?:password|publickey) for (?P<user>\S+) from (?P<ip>\S+) port (?P<port>\d+)'
)
_SSH_INVALID_USER = re.compile(
    r'Invalid user (?P<user>\S+) from (?P<ip>\S+) port (?P<port>\d+)'
)


@dataclass(frozen=True)
class AuthEvent:
    """Strukturiertes Auth-Event für den Normalizer."""

    timestamp: str
    host: str
    program: str
    user: Optional[str]
    source_ip: Optional[str]
    source_port: Optional[int]
    event_type: str
    message: str
    raw: str


def parse_syslog_line(line: str) -> Optional[dict]:
    """Parst syslog-Zeile in Komponenten; None wenn unparsebar."""
    if not line or not line.strip():
        return None
    match = SYSLOG_PATTERN.match(line.rstrip('\n'))
    return match.groupdict() if match else None


def classify_ssh_message(message: str) -> dict:
    """Klassifiziert SSH-Auth-Nachricht → event_type + extrahierte Felder."""
    checks = (
        (_SSH_FAILED, 'login_failed'),
        (_SSH_ACCEPTED, 'login_success'),
        (_SSH_INVALID_USER, 'invalid_user'),
    )
    for pattern, event_type in checks:
        m = pattern.search(message)
        if m:
            g = m.groupdict()
            port = g.get('port')
            return {
                'event_type': event_type,
                'user': g.get('user'),
                'source_ip': g.get('ip'),
                'source_port': int(port) if port else None,
            }
    return {'event_type': 'unknown', 'user': None, 'source_ip': None, 'source_port': None}


def parse_line(line: str) -> Optional[AuthEvent]:
    """Parst eine Log-Zeile in ein AuthEvent; None wenn unparsebar."""
    parts = parse_syslog_line(line)
    if parts is None:
        return None
    program = parts['program']
    info = (
        classify_ssh_message(parts['message'])
        if 'ssh' in program.lower()
        else {'event_type': 'unknown', 'user': None, 'source_ip': None, 'source_port': None}
    )
    timestamp = f"{parts['month']} {int(parts['day']):02d} {parts['time']}"
    return AuthEvent(
        timestamp=timestamp,
        host=parts['host'],
        program=program,
        user=info['user'],
        source_ip=info['source_ip'],
        source_port=info['source_port'],
        event_type=info['event_type'],
        message=parts['message'],
        raw=line.rstrip('\n'),
    )


def collect_from_lines(lines: Iterator[str]) -> Iterator[AuthEvent]:
    """Liefert AuthEvents aus Zeilen-Iterable; unparsebare werden übersprungen."""
    for line in lines:
        event = parse_line(line)
        if event is not None:
            yield event


def collect_from_file(path: Path) -> Iterator[AuthEvent]:
    """Liefert AuthEvents aus Log-Datei; unparsebare werden übersprungen."""
    with Path(path).open('r', encoding='utf-8', errors='replace') as fh:
        yield from collect_from_lines(fh)


def count_unparseable(lines: Iterator[str]) -> int:
    """Zählt nicht-leere Zeilen, die der Parser nicht verarbeiten konnte."""
    return sum(1 for line in lines if line.strip() and parse_line(line) is None)
