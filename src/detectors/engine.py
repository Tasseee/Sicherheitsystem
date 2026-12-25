"""Validierende YAML-Regelengine mit gruppierten und korrelierten Zeitfenstern."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import yaml

from normalizer.schema import Event, Finding, Severity

logger = logging.getLogger(__name__)

MAX_RULE_FINDING_CANDIDATES = 10_000
MAX_RULE_EVIDENCE_PER_CANDIDATE = 10_000
MAX_RULE_EVIDENCE_LINKS_PER_RUN = 1_000_000


class RuleEvaluationCapacityError(RuntimeError):
    """A hard per-run candidate or evidence-link limit was exceeded."""


ALLOWED_EVENT_FIELDS = {
    "id", "timestamp", "source", "host", "user", "src_ip", "action", "raw"
}
ALLOWED_RULE_FIELDS = {
    "id", "description", "severity", "match", "exclude", "threshold",
    "window_seconds", "group_by", "ip_scope", "distinct_by", "min_distinct",
    "suppress_if_matched_by",
}

@dataclass(frozen=True)
class RuleFindingCandidate:
    """Ein YAML-Finding mit stabiler Occurrence- und Evidenzidentität."""

    finding: Finding
    occurrence_key: str
    evidence_event_ids: tuple[str, ...]
    evidence_fingerprint: str
    trigger_event_id: str


def load_rules(path: str | Path) -> list[dict]:
    """Lädt YAML-Regeln, validiert das Schema und erlaubt erweiterbare IDs."""
    with Path(path).open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("rules.yaml muss ein Mapping enthalten")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("rules.yaml: 'rules' muss eine nicht-leere Liste sein")

    ids: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("Jede Regel muss ein Mapping sein")
        if any(not isinstance(key, str) for key in rule):
            raise ValueError("Regelschlüssel müssen Strings sein")
        rule_id = rule.get("id")
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise ValueError("Jede Regel benötigt eine nicht-leere String-ID")
        ids.append(rule_id)
    if len(set(ids)) != len(ids):
        raise ValueError("Regel-IDs müssen eindeutig sein")

    seen_ids: set[str] = set()
    valid_severities = {severity.value for severity in Severity}
    for rule in rules:
        rule_id = rule["id"]
        unknown_keys = set(rule).difference(ALLOWED_RULE_FIELDS)
        if unknown_keys:
            raise ValueError(f"Regel {rule_id}: unbekannte Felder: {', '.join(sorted(unknown_keys))}")
        if not isinstance(rule.get("description"), str) or not rule["description"].strip():
            raise ValueError(f"Regel {rule_id}: description fehlt")
        severity_value = rule.get("severity")
        if not isinstance(severity_value, str) or severity_value not in valid_severities:
            raise ValueError(f"Regel {rule_id}: ungültige severity")

        for mapping_name in ("match", "exclude"):
            mapping = rule.get(mapping_name, {})
            if not isinstance(mapping, dict):
                raise ValueError(f"Regel {rule_id}: {mapping_name} muss ein Mapping sein")
            if any(not isinstance(key, str) for key in mapping):
                raise ValueError(f"Regel {rule_id}: {mapping_name}-Schlüssel müssen Strings sein")
            unknown_fields = set(mapping).difference(ALLOWED_EVENT_FIELDS)
            if unknown_fields:
                raise ValueError(
                    f"Regel {rule_id}: unbekannte {mapping_name}-Felder: "
                    f"{', '.join(sorted(unknown_fields))}"
                )
            if mapping_name == "exclude" and any(not isinstance(values, list) for values in mapping.values()):
                raise ValueError(f"Regel {rule_id}: exclude-Werte müssen Listen sein")

        for field, default in (("threshold", 1), ("window_seconds", 60)):
            value = rule.get(field, default)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"Regel {rule_id}: {field} muss eine positive Ganzzahl sein")

        for field in ("group_by", "distinct_by"):
            value = rule.get(field)
            if value is not None and (not isinstance(value, str) or value not in ALLOWED_EVENT_FIELDS):
                raise ValueError(f"Regel {rule_id}: ungültiges {field}-Feld")

        if (
            rule.get("group_by") is not None
            and rule.get("distinct_by") is not None
            and rule.get("group_by") == rule.get("distinct_by")
        ):
            raise ValueError(f"Regel {rule_id}: group_by und distinct_by müssen verschieden sein")

        min_distinct = rule.get("min_distinct")
        if rule.get("distinct_by") is None and min_distinct is not None:
            raise ValueError(f"Regel {rule_id}: min_distinct benötigt distinct_by")
        if rule.get("distinct_by") is not None:
            if isinstance(min_distinct, bool) or not isinstance(min_distinct, int) or min_distinct < 2:
                raise ValueError(f"Regel {rule_id}: min_distinct muss mindestens 2 sein")
            if min_distinct > rule.get("threshold", 1):
                raise ValueError(f"Regel {rule_id}: min_distinct darf threshold nicht überschreiten")

        ip_scope = rule.get("ip_scope", "any")
        if not isinstance(ip_scope, str) or ip_scope not in {"any", "global"}:
            raise ValueError(f"Regel {rule_id}: ungültiger ip_scope")

        suppressors = rule.get("suppress_if_matched_by", [])
        if (not isinstance(suppressors, list)
                or any(not isinstance(value, str) or not value for value in suppressors)
                or len(set(suppressors)) != len(suppressors)):
            raise ValueError(f"Regel {rule_id}: suppress_if_matched_by muss eine eindeutige ID-Liste sein")
        unknown_suppressors = set(suppressors).difference(seen_ids)
        if unknown_suppressors:
            raise ValueError(
                f"Regel {rule_id}: Unterdrücker müssen vorher definiert sein: "
                f"{', '.join(sorted(unknown_suppressors))}"
            )
        seen_ids.add(rule_id)

    return rules


def _parse_ts(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Event-Zeitstempel muss ein String sein")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Event-Zeitstempel ist kein gültiges ISO-8601-Datum") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Event-Zeitstempel benötigt einen Zeitzonenoffset")
    return parsed.astimezone(timezone.utc)


def _event_dict(event: Event | dict) -> dict:
    if isinstance(event, Event):
        return event.to_dict()
    if isinstance(event, dict):
        return dict(event)
    raise TypeError("Events müssen Event-Objekte oder Dictionaries sein")


def _matches(event: Event | dict, match: dict, exclude: dict | None) -> bool:
    values = _event_dict(event)
    if any(values.get(key) != expected for key, expected in (match or {}).items()):
        return False
    if any(values.get(key) in excluded for key, excluded in (exclude or {}).items()):
        return False
    return True


def _is_global_ip(value: str | None) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        return ipaddress.ip_address(value).is_global
    except (TypeError, ValueError):
        return False


def _finding(
    rule: dict,
    event_count: int,
    detected_at: datetime | None = None,
) -> Finding:
    if detected_at is None:
        detected_value = datetime.now(timezone.utc).isoformat(timespec="seconds")
    else:
        if detected_at.tzinfo is None or detected_at.utcoffset() is None:
            raise ValueError("detected_at must be timezone-aware")
        detected_value = detected_at.astimezone(timezone.utc).isoformat()
    finding = Finding(
        rule_id=rule["id"],
        detected_at=detected_value,
        severity=rule["severity"],
        description=rule["description"],
        event_count=event_count,
    )
    finding.validate()
    return finding


def _rule_candidate(
    rule: dict,
    group_by: str | None,
    group_value: str,
    cluster: list[tuple[int, Event, dict, datetime]],
    detected_at: datetime | None,
) -> RuleFindingCandidate:
    """Creates a stable candidate anchored to the first event in a cluster."""
    evidence_ids = tuple(sorted({item[1].id for item in cluster}))
    if not evidence_ids:
        raise ValueError("rule cluster cannot be empty")
    if len(evidence_ids) > MAX_RULE_EVIDENCE_PER_CANDIDATE:
        raise RuleEvaluationCapacityError(
            f"rule evidence exceeds {MAX_RULE_EVIDENCE_PER_CANDIDATE} links per candidate"
        )
    # Anchor to the first event in the cluster. As a normal burst grows
    # with later log entries, its logical occurrence keeps the same identity.
    trigger_event_id = cluster[0][1].id
    fingerprint_payload = json.dumps(
        evidence_ids, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    evidence_fingerprint = hashlib.sha256(fingerprint_payload).hexdigest()
    occurrence_payload = {
        "format_version": 1,
        "namespace": "yaml-rule",
        "rule_id": rule["id"],
        "group_by": group_by or "_all",
        "group_value": group_value,
        "anchor_event_id": trigger_event_id,
    }
    occurrence_bytes = json.dumps(
        occurrence_payload, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    occurrence_key = hashlib.sha256(occurrence_bytes).hexdigest()
    finding = _finding(rule, len(evidence_ids), detected_at)
    return RuleFindingCandidate(
        finding=finding,
        occurrence_key=occurrence_key,
        evidence_event_ids=evidence_ids,
        evidence_fingerprint=evidence_fingerprint,
        trigger_event_id=trigger_event_id,
    )


def evaluate_candidates(
    events: Iterable[Event],
    rules: list[dict],
    evaluation_time_utc: datetime | None = None,
) -> list[RuleFindingCandidate]:
    """Wendet Regeln an und fasst überlappende Fenster pro Gruppe zusammen.

    Events mit ungültigem Zeitstempel werden mit einer knappen Warnung
    übersprungen. Findings früherer Regeln können dieselben Events in
    nachfolgenden Regeln (z. B. einer Low-Baseline) unterdrücken.
    Die Deduplizierung gilt nur innerhalb dieses Aufrufs; persistente Idempotenz
    benötigt später einen Scheduler-/Storage-Cursor.
    """
    if evaluation_time_utc is not None and (
        evaluation_time_utc.tzinfo is None or evaluation_time_utc.utcoffset() is None
    ):
        raise ValueError("evaluation_time_utc must be timezone-aware")

    prepared: list[tuple[int, Event, dict, datetime]] = []
    seen_event_ids: set[str] = set()
    for index, event in enumerate(events):
        values: dict = {}
        try:
            values = _event_dict(event)
            normalized = Event.from_dict(values)
            normalized.validate()
            event_time = _parse_ts(normalized.timestamp)
        except (TypeError, ValueError) as exc:
            event_id = str(values.get("id", "unknown"))[:64] if isinstance(values, dict) else "unknown"
            logger.warning(
                "Event mit ungültigem Contract/Zeitstempel wird übersprungen (id=%s): %s",
                event_id, exc,
            )
            continue

        if normalized.id in seen_event_ids:
            logger.warning("Doppeltes Event wird übersprungen (id=%s)", normalized.id[:64])
            continue
        seen_event_ids.add(normalized.id)
        prepared.append((index, normalized, normalized.to_dict(), event_time))

    candidates: list[RuleFindingCandidate] = []
    total_evidence_links = 0
    covered_by_rule: dict[str, set[int]] = {}

    for rule in rules:
        suppressed_indexes: set[int] = set()
        for suppressor in rule.get("suppress_if_matched_by", []):
            suppressed_indexes.update(covered_by_rule.get(suppressor, set()))

        matched = [
            item for item in prepared
            if item[0] not in suppressed_indexes
            and _matches(item[1], rule.get("match", {}), rule.get("exclude"))
        ]
        if rule.get("ip_scope") == "global":
            matched = [item for item in matched if _is_global_ip(item[2].get("src_ip"))]

        distinct_by = rule.get("distinct_by")
        if distinct_by:
            # Events ohne den Distinct-Wert dürfen den Event-Schwellwert nicht auffüllen.
            matched = [
                item for item in matched
                if isinstance(item[2].get(distinct_by), str)
                and item[2][distinct_by].strip()
            ]

        groups: dict[str, list[tuple[int, Event, dict, datetime]]] = defaultdict(list)
        group_by = rule.get("group_by")
        for item in matched:
            group_value = item[2].get(group_by) if group_by else "_all"
            if not isinstance(group_value, str) or not group_value.strip():
                continue
            groups[group_value].append(item)

        rule_coverage: set[int] = set()
        window_delta = timedelta(seconds=rule.get("window_seconds", 60))
        threshold = rule.get("threshold", 1)
        min_distinct = rule.get("min_distinct", 0)

        for group_value, group in groups.items():
            group.sort(key=lambda item: (item[3], item[0]))
            left = 0
            active_start: int | None = None
            active_end = -1
            distinct_counts: dict[str, int] = defaultdict(int)
            distinct_total = 0

            def flush_active() -> None:
                nonlocal active_start, active_end, total_evidence_links
                if active_start is None:
                    return
                cluster = group[active_start:active_end + 1]
                candidate = _rule_candidate(
                    rule, group_by, group_value, cluster, evaluation_time_utc
                )
                candidates.append(candidate)
                total_evidence_links += len(candidate.evidence_event_ids)
                if len(candidates) > MAX_RULE_FINDING_CANDIDATES:
                    raise RuleEvaluationCapacityError(
                        f"YAML finding candidates exceed {MAX_RULE_FINDING_CANDIDATES}"
                    )
                if total_evidence_links > MAX_RULE_EVIDENCE_LINKS_PER_RUN:
                    raise RuleEvaluationCapacityError(
                        f"YAML evidence links exceed {MAX_RULE_EVIDENCE_LINKS_PER_RUN}"
                    )
                rule_coverage.update(item[0] for item in cluster)
                active_start = None
                active_end = -1

            for right, current in enumerate(group):
                if distinct_by:
                    current_value = current[2].get(distinct_by)
                    if isinstance(current_value, str) and current_value:
                        if distinct_counts[current_value] == 0:
                            distinct_total += 1
                        distinct_counts[current_value] += 1

                while left <= right and current[3] - group[left][3] > window_delta:
                    if distinct_by:
                        old_value = group[left][2].get(distinct_by)
                        if isinstance(old_value, str) and old_value:
                            distinct_counts[old_value] -= 1
                            if distinct_counts[old_value] == 0:
                                distinct_total -= 1
                    left += 1

                enough_events = right - left + 1 >= threshold
                enough_distinct = not distinct_by or distinct_total >= min_distinct
                if enough_events and enough_distinct:
                    if active_start is not None and left > active_end:
                        flush_active()
                    if active_start is None:
                        active_start = left
                    active_end = right
                elif active_start is not None and left > active_end:
                    flush_active()

            flush_active()

        covered_by_rule[rule["id"]] = rule_coverage

    return candidates


def evaluate(events: Iterable[Event], rules: list[dict]) -> list[Finding]:
    """Compatibility API: evaluate YAML rules and return only public Findings."""
    return [candidate.finding for candidate in evaluate_candidates(events, rules)]
