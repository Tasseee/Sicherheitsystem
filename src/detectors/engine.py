"""Generische, validierende YAML-Regelengine für kanonische Events."""

from __future__ import annotations

import ipaddress
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import yaml

from normalizer.schema import Event, Finding, Severity

EXPECTED_RULE_IDS = {
    "ssh_bruteforce", "root_login_external", "single_failed_login"
}
ALLOWED_EVENT_FIELDS = {
    "id", "timestamp", "source", "host", "user", "src_ip", "action", "raw"
}


def load_rules(path: str | Path) -> list[dict]:
    """Lädt YAML-Regeln und prüft Form, IDs, Severity und positive Schwellwerte."""
    with Path(path).open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("rules.yaml muss ein Mapping enthalten")
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError("rules.yaml: 'rules' muss eine Liste sein")
    ids = [rule.get("id") for rule in rules if isinstance(rule, dict)]
    if len(ids) != len(rules) or any(not isinstance(rule_id, str) or not rule_id for rule_id in ids):
        raise ValueError("Jede Regel benötigt eine nicht-leere String-ID")
    if len(set(ids)) != len(ids):
        raise ValueError("Regeln müssen eindeutige IDs besitzen")
    if set(ids) != EXPECTED_RULE_IDS:
        raise ValueError(f"Regel-IDs müssen exakt {sorted(EXPECTED_RULE_IDS)} sein")

    for rule in rules:
        if not isinstance(rule.get("description"), str) or not rule["description"].strip():
            raise ValueError(f"Regel {rule['id']}: description fehlt")
        if rule.get("severity") not in {severity.value for severity in Severity}:
            raise ValueError(f"Regel {rule['id']}: ungültige severity")
        if not isinstance(rule.get("match", {}), dict):
            raise ValueError(f"Regel {rule['id']}: match muss ein Mapping sein")
        if not isinstance(rule.get("exclude", {}), dict):
            raise ValueError(f"Regel {rule['id']}: exclude muss ein Mapping sein")
        if any(not isinstance(values, list) for values in rule.get("exclude", {}).values()):
            raise ValueError(f"Regel {rule['id']}: exclude-Werte müssen Listen sein")
        if set(rule.get("match", {})).difference(ALLOWED_EVENT_FIELDS):
            raise ValueError(f"Regel {rule['id']}: unbekanntes match-Feld")
        for field in ("threshold", "window_seconds"):
            value = rule.get(field, 1 if field == "threshold" else 60)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"Regel {rule['id']}: {field} muss positiv sein")
        if rule.get("group_by") is not None and rule["group_by"] not in ALLOWED_EVENT_FIELDS:
            raise ValueError(f"Regel {rule['id']}: ungültiges group_by-Feld")
        if rule.get("ip_scope", "any") not in {"any", "global"}:
            raise ValueError(f"Regel {rule['id']}: ungültiger ip_scope")
    return rules


def _parse_ts(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Event-Zeitstempel benötigt einen Zeitzonenoffset")
    return parsed.astimezone(timezone.utc)


def _event_dict(event: Event | dict) -> dict:
    return event.to_dict() if isinstance(event, Event) else dict(event)


def _matches(event: Event | dict, match: dict, exclude: dict | None) -> bool:
    values = _event_dict(event)
    for key, expected in (match or {}).items():
        if values.get(key) != expected:
            return False
    for key, excluded in (exclude or {}).items():
        if values.get(key) in excluded:
            return False
    return True


def _is_global_ip(value: str | None) -> bool:
    if not value:
        return False
    try:
        return ipaddress.ip_address(value).is_global
    except ValueError:
        return False


def evaluate(events: Iterable[Event], rules: list[dict]) -> list[Finding]:
    """Wendet die validierten Regeln auf Events an und liefert Findings."""
    event_list = list(events)
    findings: list[Finding] = []

    for rule in rules:
        match = rule.get("match", {})
        exclude = rule.get("exclude")
        matched = [event for event in event_list if _matches(event, match, exclude)]
        if rule.get("ip_scope") == "global":
            matched = [event for event in matched if _is_global_ip(_event_dict(event).get("src_ip"))]

        group_by = rule.get("group_by")
        groups: dict[str, list[Event]] = defaultdict(list)
        if group_by:
            for event in matched:
                key = _event_dict(event).get(group_by)
                if key is not None:
                    groups[str(key)].append(event)
        elif matched:
            groups["_all"] = matched

        threshold = rule.get("threshold", 1)
        window_delta = timedelta(seconds=rule.get("window_seconds", 60))
        for group in groups.values():
            group.sort(key=lambda event: _parse_ts(_event_dict(event)["timestamp"]))
            start_index = 0
            while start_index < len(group):
                start_time = _parse_ts(_event_dict(group[start_index])["timestamp"])
                end_index = start_index
                while end_index < len(group):
                    event_time = _parse_ts(_event_dict(group[end_index])["timestamp"])
                    if event_time - start_time > window_delta:
                        break
                    end_index += 1
                count = end_index - start_index
                if count >= threshold:
                    finding = Finding(
                        rule_id=rule["id"],
                        detected_at=datetime.now(timezone.utc).isoformat(),
                        severity=rule["severity"],
                        description=rule["description"],
                        event_count=count,
                    )
                    finding.validate()
                    findings.append(finding)
                    start_index = end_index
                else:
                    start_index += 1

    return findings
