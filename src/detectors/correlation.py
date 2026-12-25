"""Deterministic event-time correlation for the Phase-9 MVP."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import UUID

from normalizer.schema import Event, Finding

RULE_LOGIN_SEQUENCE = "temporal_failed_login_then_success"
RULE_SUDO_ACCOUNT_SEQUENCE = "temporal_sudo_then_user_added"
DEFAULT_HORIZON_SECONDS = 3600
MIN_HORIZON_SECONDS = 60
MAX_HORIZON_SECONDS = 86400
CASE_A_LOOKBACK_SECONDS = 300
CASE_B_LOOKBACK_SECONDS = 600
MIN_FAILED_LOGINS = 5
MAX_EVENTS_PER_RUN = 100_000
MAX_CANDIDATES_PER_RUN = 10_000
MAX_EVIDENCE_PER_CANDIDATE = 10_000
MAX_EVIDENCE_LINKS_PER_RUN = 1_000_000
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class EventIdentityConflict(ValueError):
    """The same event ID was supplied with semantically different content."""


class CorrelationCapacityError(RuntimeError):
    """A hard Phase-9 event/candidate/evidence limit was exceeded."""


@dataclass(frozen=True)
class FindingCandidate:
    finding: Finding
    occurrence_key: str
    evidence_event_ids: tuple[str, ...]
    evidence_fingerprint: str
    trigger_event_id: str


@dataclass(frozen=True)
class _PreparedEvent:
    event: Event
    timestamp_us: int
    host_key: str
    user_key: str | None
    src_ip_key: str | None
    canonical: tuple[Any, ...]


def _parse_aware(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include an explicit timezone offset")
    return parsed.astimezone(timezone.utc)


def _epoch_microseconds(value: datetime) -> int:
    delta = value - _EPOCH
    return ((delta.days * 86_400 + delta.seconds) * 1_000_000) + delta.microseconds


def _canonical_host(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip().casefold()


def _canonical_user(value: str | None) -> str | None:
    if value is None:
        return None
    return unicodedata.normalize("NFC", value).strip()


def _canonical_ip(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return ""
    try:
        return ipaddress.ip_address(stripped).compressed
    except ValueError:
        return stripped


def _extract_event(raw: Any) -> tuple[Event, int | None]:
    """Accept an Event/dict or the storage wrapper {event, timestamp_us}."""
    if isinstance(raw, Mapping) and "event" in raw and "timestamp_us" in raw:
        event_data = raw["event"]
        if not isinstance(event_data, Mapping):
            raise TypeError("stored event wrapper must contain an event mapping")
        timestamp_us = raw["timestamp_us"]
        if isinstance(timestamp_us, bool) or not isinstance(timestamp_us, int):
            raise ValueError("stored timestamp_us must be an integer")
        return Event.from_dict(dict(event_data)), timestamp_us
    if isinstance(raw, Event):
        return raw, None
    if isinstance(raw, Mapping):
        return Event.from_dict(dict(raw)), None
    raise TypeError("events must be Event objects, event mappings or stored event wrappers")


def _prepare_event(raw: Any) -> _PreparedEvent:
    event, stored_timestamp_us = _extract_event(raw)
    event.validate()
    timestamp = _parse_aware(event.timestamp, "event.timestamp")
    computed_us = _epoch_microseconds(timestamp)
    if stored_timestamp_us is not None and stored_timestamp_us != computed_us:
        raise ValueError(
            f"stored timestamp_us does not match the canonical timestamp for event {event.id}"
        )

    host_key = _canonical_host(event.host)
    user_key = _canonical_user(event.user)
    ip_key = _canonical_ip(event.src_ip)
    canonical = (
        timestamp.isoformat(),
        event.source,
        host_key,
        user_key,
        ip_key,
        event.action,
        event.raw,
    )
    return _PreparedEvent(event, computed_us, host_key, user_key, ip_key, canonical)


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _occurrence_key(rule_id: str, host: str, trigger_id: str, user: str | None) -> str:
    group: dict[str, str] = {"host": host}
    if user is not None:
        group["user"] = user
    payload = {
        "format_version": 1,
        "rule_id": rule_id,
        "group": group,
        "trigger_event_id": trigger_id,
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _evidence_fingerprint(event_ids: Iterable[str]) -> tuple[str, tuple[str, ...]]:
    canonical_ids = tuple(sorted(set(event_ids)))
    digest = hashlib.sha256(_canonical_json(canonical_ids)).hexdigest()
    return digest, canonical_ids


def _candidate(
    *,
    rule_id: str,
    host: str,
    user: str | None,
    trigger: _PreparedEvent,
    evidence: Iterable[_PreparedEvent],
    evaluation_time: datetime,
) -> FindingCandidate:
    event_ids = [item.event.id for item in evidence]
    event_ids.append(trigger.event.id)
    fingerprint, canonical_ids = _evidence_fingerprint(event_ids)
    if len(canonical_ids) > MAX_EVIDENCE_PER_CANDIDATE:
        raise CorrelationCapacityError(
            f"evidence links per candidate exceed {MAX_EVIDENCE_PER_CANDIDATE}"
        )
    occurrence_key = _occurrence_key(
        rule_id, host, trigger.event.id, user
    )
    if rule_id == RULE_LOGIN_SEQUENCE:
        severity = "medium"
        description = (
            f"Mindestens fünf fehlgeschlagene Anmeldungen und ein späterer erfolgreicher "
            f"Login für Benutzer {user!r} auf Host {host!r} innerhalb von "
            f"{CASE_A_LOOKBACK_SECONDS} Sekunden beobachtet. Dies belegt weder denselben "
            "Client noch dieselbe Sitzung oder eine erfolgreiche Kompromittierung."
        )
    else:
        severity = "low"
        description = (
            f"sudo-Aktivität und eine spätere Kontoanlage auf Host {host!r} innerhalb von "
            f"{CASE_B_LOOKBACK_SECONDS} Sekunden beobachtet. Das Event-Schema belegt nicht, "
            "dass der sudo-Benutzer das Konto angelegt hat oder dass eine Persistenzmaßnahme vorliegt."
        )
    finding = Finding(
        rule_id=rule_id,
        detected_at=evaluation_time.isoformat(),
        severity=severity,
        description=description,
        event_count=len(canonical_ids),
    )
    finding.validate()
    return FindingCandidate(
        finding=finding,
        occurrence_key=occurrence_key,
        evidence_event_ids=canonical_ids,
        evidence_fingerprint=fingerprint,
        trigger_event_id=trigger.event.id,
    )


def _correlate_group(
    group_events: list[_PreparedEvent],
    *,
    rule_id: str,
    evidence_action: str,
    trigger_action: str,
    lookback_seconds: int,
    minimum_evidence: int,
    host: str,
    user: str | None,
    evaluation_time: datetime,
) -> list[FindingCandidate]:
    ordered = sorted(
        group_events,
        key=lambda item: (item.timestamp_us, item.event.id),
    )
    lookback_us = lookback_seconds * 1_000_000
    evidence: deque[_PreparedEvent] = deque()
    candidates: list[FindingCandidate] = []

    index = 0
    while index < len(ordered):
        timestamp_us = ordered[index].timestamp_us
        batch_end = index + 1
        while batch_end < len(ordered) and ordered[batch_end].timestamp_us == timestamp_us:
            batch_end += 1
        batch = ordered[index:batch_end]

        cutoff = timestamp_us - lookback_us
        while evidence and evidence[0].timestamp_us < cutoff:
            evidence.popleft()

        # All triggers at this exact timestamp see the same strictly earlier evidence.
        for item in batch:
            if item.event.action != trigger_action:
                continue
            if len(evidence) < minimum_evidence:
                continue
            candidates.append(_candidate(
                rule_id=rule_id,
                host=host,
                user=user,
                trigger=item,
                evidence=tuple(evidence),
                evaluation_time=evaluation_time,
            ))

        # Add evidence only after every trigger in the timestamp batch was evaluated.
        for item in batch:
            if item.event.action == evidence_action:
                evidence.append(item)
        index = batch_end

    return candidates


def correlate_events(
    events: Iterable[Any],
    evaluation_time_utc: datetime | str,
    horizon_seconds: int = DEFAULT_HORIZON_SECONDS,
) -> list[FindingCandidate]:
    """Return deterministic FindingCandidates for the two approved MVP cases.

    Time intervals are left-inclusive/right-exclusive. Evidence from a timestamp
    batch is visible only to strictly later timestamps. Events should be loaded
    from the persistent storage API; raw snapshots are not an approved source.
    """
    if isinstance(evaluation_time_utc, str):
        evaluation_time = _parse_aware(evaluation_time_utc, "evaluation_time_utc")
    elif isinstance(evaluation_time_utc, datetime):
        if evaluation_time_utc.tzinfo is None or evaluation_time_utc.utcoffset() is None:
            raise ValueError("evaluation_time_utc must be timezone-aware")
        evaluation_time = evaluation_time_utc.astimezone(timezone.utc)
    else:
        raise TypeError("evaluation_time_utc must be a timezone-aware datetime or ISO string")

    if (
        isinstance(horizon_seconds, bool) or not isinstance(horizon_seconds, int)
        or not MIN_HORIZON_SECONDS <= horizon_seconds <= MAX_HORIZON_SECONDS
    ):
        raise ValueError(
            f"horizon_seconds must be between {MIN_HORIZON_SECONDS} and {MAX_HORIZON_SECONDS}"
        )

    evaluation_us = _epoch_microseconds(evaluation_time)
    trigger_start_us = evaluation_us - horizon_seconds * 1_000_000
    load_start_us = trigger_start_us - CASE_B_LOOKBACK_SECONDS * 1_000_000

    seen: dict[str, tuple[Any, ...]] = {}
    prepared: list[_PreparedEvent] = []
    for raw in events:
        if len(prepared) > MAX_EVENTS_PER_RUN:
            raise CorrelationCapacityError(
                f"loaded events exceed {MAX_EVENTS_PER_RUN}"
            )
        item = _prepare_event(raw)
        existing = seen.get(item.event.id)
        if existing is not None:
            if existing != item.canonical:
                raise EventIdentityConflict(
                    f"event ID {item.event.id} has conflicting canonical content"
                )
            continue
        seen[item.event.id] = item.canonical
        # The repository should return this exact interval. The engine repeats
        # the bound check so direct callers cannot widen event-time visibility.
        if load_start_us <= item.timestamp_us < evaluation_us:
            prepared.append(item)

    groups_a: dict[tuple[str, str], list[_PreparedEvent]] = defaultdict(list)
    groups_b: dict[str, list[_PreparedEvent]] = defaultdict(list)
    for item in prepared:
        if not item.host_key:
            continue
        if item.event.action in {"login_failed", "login_success"}:
            if item.user_key:
                groups_a[(item.host_key, item.user_key)].append(item)
        if item.event.action in {"sudo_command", "user_added"}:
            groups_b[item.host_key].append(item)

    candidates: list[FindingCandidate] = []
    for (host, user), group in sorted(groups_a.items()):
        group.sort(key=lambda item: (item.timestamp_us, item.event.id))
        # Triggers are limited to the configured rolling horizon. Older events
        # remain in the group as possible evidence for an in-horizon trigger.
        selected = [
            item for item in group
            if item.event.action == "login_failed"
            or (
                item.event.action == "login_success"
                and trigger_start_us <= item.timestamp_us < evaluation_us
            )
        ]
        candidates.extend(_correlate_group(
            selected,
            rule_id=RULE_LOGIN_SEQUENCE,
            evidence_action="login_failed",
            trigger_action="login_success",
            lookback_seconds=CASE_A_LOOKBACK_SECONDS,
            minimum_evidence=MIN_FAILED_LOGINS,
            host=host,
            user=user,
            evaluation_time=evaluation_time,
        ))

    for host, group in sorted(groups_b.items()):
        group.sort(key=lambda item: (item.timestamp_us, item.event.id))
        selected = [
            item for item in group
            if item.event.action == "sudo_command"
            or (
                item.event.action == "user_added"
                and trigger_start_us <= item.timestamp_us < evaluation_us
            )
        ]
        candidates.extend(_correlate_group(
            selected,
            rule_id=RULE_SUDO_ACCOUNT_SEQUENCE,
            evidence_action="sudo_command",
            trigger_action="user_added",
            lookback_seconds=CASE_B_LOOKBACK_SECONDS,
            minimum_evidence=1,
            host=host,
            user=None,
            evaluation_time=evaluation_time,
        ))

    candidates.sort(key=lambda item: (
        item.finding.rule_id,
        item.trigger_event_id,
        item.occurrence_key,
    ))
    if len(candidates) > MAX_CANDIDATES_PER_RUN:
        raise CorrelationCapacityError(
            f"finding candidates exceed {MAX_CANDIDATES_PER_RUN}"
        )
    total_links = sum(len(item.evidence_event_ids) for item in candidates)
    if total_links > MAX_EVIDENCE_LINKS_PER_RUN:
        raise CorrelationCapacityError(
            f"evidence links exceed {MAX_EVIDENCE_LINKS_PER_RUN}"
        )
    return candidates
