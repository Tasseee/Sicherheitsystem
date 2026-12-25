"""Kanonische Event- und Finding-Datenmodelle gemäß docs/CONTRACTS.md."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

# Gemeinsame Obergrenze für Collector und Normalizer (Unicode-Zeichen).
MAX_LOG_LINE_LENGTH = 65_536


class EventAction(str, Enum):
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILED = "login_failed"
    SUDO_COMMAND = "sudo_command"
    USER_ADDED = "user_added"
    PROCESS_START = "process_start"
    POWERSHELL_PROCESS_START = "powershell_process_start"
    POWERSHELL_SCRIPT_BLOCK = "powershell_script_block"
    SERVICE_INSTALLED = "service_installed"
    NETWORK_CONNECTION_BLOCKED = "network_connection_blocked"
    LOG_CLEARED = "log_cleared"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class Event:
    """Kanonisches Event. user und src_ip sind optionale Contract-Felder."""

    id: str
    timestamp: str
    source: str
    host: str
    action: str
    raw: str
    user: Optional[str] = None
    src_ip: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        required = {"id", "timestamp", "source", "host", "action", "raw"}
        missing = required.difference(data)
        if missing:
            raise ValueError(f"Event-Felder fehlen: {', '.join(sorted(missing))}")
        allowed = required | {"user", "src_ip"}
        extra = set(data).difference(allowed)
        if extra:
            raise ValueError(f"Unbekannte Event-Felder: {', '.join(sorted(extra))}")
        return cls(
            id=data["id"],
            timestamp=data["timestamp"],
            source=data["source"],
            host=data["host"],
            action=data["action"],
            raw=data["raw"],
            user=data.get("user"),
            src_ip=data.get("src_ip"),
        )

    def validate(self) -> None:
        for name in ("id", "timestamp", "source", "host", "action", "raw"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} fehlt oder ist kein String")
        try:
            parsed_id = UUID(self.id)
        except (ValueError, AttributeError) as exc:
            raise ValueError("id muss eine UUIDv4 sein") from exc
        if parsed_id.version != 4:
            raise ValueError("id muss eine UUIDv4 sein")
        try:
            timestamp = datetime.fromisoformat(self.timestamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp muss ISO-8601 sein") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("timestamp benötigt einen Zeitzonenoffset")
        if self.action not in {action.value for action in EventAction}:
            raise ValueError(f"ungültige action: {self.action!r}")
        if self.user is not None and not isinstance(self.user, str):
            raise ValueError("user muss String oder null sein")
        if self.src_ip is not None and not isinstance(self.src_ip, str):
            raise ValueError("src_ip muss String oder null sein")


@dataclass
class Finding:
    """Kanonischer Befund gemäß docs/CONTRACTS.md."""

    rule_id: str
    detected_at: str
    severity: str
    description: str
    event_count: int

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> None:
        for name in ("rule_id", "detected_at", "severity", "description"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} fehlt oder ist kein String")
        try:
            detected = datetime.fromisoformat(self.detected_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("detected_at muss ISO-8601 sein") from exc
        if detected.tzinfo is None or detected.utcoffset() is None:
            raise ValueError("detected_at benötigt einen Zeitzonenoffset")
        if self.severity not in {severity.value for severity in Severity}:
            raise ValueError(f"ungültige severity: {self.severity!r}")
        if isinstance(self.event_count, bool) or not isinstance(self.event_count, int) or self.event_count < 1:
            raise ValueError("event_count muss eine positive Ganzzahl sein")
