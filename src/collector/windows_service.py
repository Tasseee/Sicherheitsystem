"""Windows Event Log polling service backed by a persistent EventRecordID cursor."""
from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from collector.windows_eventlog import (
    MAX_BATCH_RECORDS,
    WindowsEventLogError,
    parse_event_xml,
    query_event_records,
    validate_channel,
)
from detectors.engine import RuleEvaluationCapacityError, evaluate_candidates, load_rules
from normalizer.schema import Event
from storage import db, windows_eventlog as eventlog_storage
from storage.correlation import (
    CorrelationStorageCapacityError,
    get_events_for_correlation,
    get_existing_occurrence_keys,
    persist_finding_candidates,
)

LOGGER = logging.getLogger("mini_soc.windows_collector")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "windows-sources.yaml"
DEFAULT_RULES = ROOT / "src" / "detectors" / "rules.yaml"
DEFAULT_POLL_INTERVAL = 10
DEFAULT_HORIZON_SECONDS = 3600
DEFAULT_MAX_EVENTS = 100_000


def _positive_int(value: Any, name: str, *, minimum: int = 1, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def validate_windows_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("configuration root must be a mapping")
    allowed = {
        "sources", "poll_interval_seconds", "horizon_seconds",
        "max_events", "max_batch_records", "collect_blocked_network_events",
    }
    unknown = set(config).difference(allowed)
    if unknown:
        raise ValueError(f"unknown configuration keys: {', '.join(sorted(unknown))}")
    collect_blocked_network_events = config.get("collect_blocked_network_events", False)
    if not isinstance(collect_blocked_network_events, bool):
        raise ValueError("collect_blocked_network_events must be a boolean")

    raw_sources = config.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ValueError("configuration must contain a non-empty sources list")

    sources: list[dict[str, str]] = []
    source_ids: set[str] = set()
    for index, raw in enumerate(raw_sources):
        if not isinstance(raw, dict):
            raise ValueError(f"sources[{index}] must be a mapping")
        extra = set(raw).difference({"source_id", "channel", "enabled"})
        if extra:
            raise ValueError(
                f"sources[{index}] has unknown keys: {', '.join(sorted(extra))}"
            )
        source_id = raw.get("source_id")
        channel = raw.get("channel")
        enabled = raw.get("enabled", True)
        if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 256:
            raise ValueError(f"sources[{index}].source_id must be a non-empty string")
        if source_id in source_ids:
            raise ValueError(f"duplicate source_id: {source_id}")
        source_ids.add(source_id)
        validate_channel(channel)
        if not isinstance(enabled, bool):
            raise ValueError(f"sources[{index}].enabled must be a boolean")
        if enabled:
            sources.append({"source_id": source_id, "channel": channel})
    if not sources:
        raise ValueError("at least one Windows Event Log source must be enabled")
    if collect_blocked_network_events and not any(
        source["channel"] == "Security" for source in sources
    ):
        raise ValueError("blocked network events require an enabled Security channel")

    poll_interval = _positive_int(
        config.get("poll_interval_seconds", DEFAULT_POLL_INTERVAL),
        "poll_interval_seconds", maximum=3600,
    )
    horizon = _positive_int(
        config.get("horizon_seconds", DEFAULT_HORIZON_SECONDS),
        "horizon_seconds", minimum=60, maximum=86400,
    )
    max_events = _positive_int(
        config.get("max_events", DEFAULT_MAX_EVENTS),
        "max_events", maximum=DEFAULT_MAX_EVENTS,
    )
    batch = _positive_int(
        config.get("max_batch_records", 100),
        "max_batch_records", maximum=MAX_BATCH_RECORDS,
    )
    return {
        "sources": sorted(sources, key=lambda source: source["source_id"]),
        "poll_interval_seconds": poll_interval,
        "horizon_seconds": horizon,
        "max_events": max_events,
        "max_batch_records": batch,
        "collect_blocked_network_events": collect_blocked_network_events,
    }


def load_windows_config(path: str | Path = DEFAULT_CONFIG) -> dict[str, Any]:
    config_path = Path(path).expanduser()
    try:
        with config_path.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Windows configuration not found: {config_path}. "
            "Copy config/windows-sources.example.yaml to config/windows-sources.yaml."
        ) from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid Windows YAML configuration: {config_path}") from exc
    return validate_windows_config(raw)


def _poll_source(
    source: dict[str, str],
    *,
    max_batch_records: int,
    reader: Callable[..., list],
    collect_blocked_network_events: bool = False,
) -> dict[str, Any]:
    source_id = source["source_id"]
    channel = source["channel"]
    state = eventlog_storage.register_source(source_id, channel)
    generation_reset = False

    if not state["initialized"]:
        records = reader(channel, after_record_id=None, limit=max_batch_records)
    else:
        records = reader(
            channel, after_record_id=int(state["last_record_id"]),
            limit=max_batch_records,
        )
        if not records:
            latest = reader(channel, after_record_id=None, limit=1)
            if latest and latest[-1].record_id < int(state["last_record_id"]):
                state = eventlog_storage.reset_generation(
                    source_id,
                    expected_generation_id=state["generation_id"],
                    expected_cursor_version=state["cursor_version"],
                )
                generation_reset = True
                records = reader(channel, after_record_id=None, limit=max_batch_records)

    records = sorted(records, key=lambda item: item.record_id)
    for left, right in zip(records, records[1:]):
        if left.record_id == right.record_id and left.xml != right.xml:
            raise WindowsEventLogError(
                f"conflicting Windows XML for RecordID {left.record_id}"
            )
    deduplicated = []
    for record in records:
        if deduplicated and record.record_id == deduplicated[-1].record_id:
            continue
        deduplicated.append(record)
    records = deduplicated

    expected_last = int(state["last_record_id"])
    record_gap = bool(
        state["initialized"] and not generation_reset and records
        and records[0].record_id > expected_last + 1
    )
    prepared = []
    for record in records:
        parsed_record_id, event = parse_event_xml(
            record.xml, channel,
            include_blocked_network_events=collect_blocked_network_events,
        )
        if parsed_record_id != record.record_id:
            raise WindowsEventLogError("Windows XML RecordID did not match query result")
        prepared.append((record.record_id, event))

    if records:
        new_last = records[-1].record_id
        commit = eventlog_storage.commit_batch(
            source_id,
            expected_generation_id=state["generation_id"],
            expected_cursor_version=state["cursor_version"],
            expected_last_record_id=expected_last,
            records=prepared,
            new_last_record_id=new_last,
            initialized=True,
        )
    elif not state["initialized"]:
        commit = eventlog_storage.commit_batch(
            source_id,
            expected_generation_id=state["generation_id"],
            expected_cursor_version=state["cursor_version"],
            expected_last_record_id=expected_last,
            records=[],
            new_last_record_id=expected_last,
            initialized=True,
        )
    else:
        commit = {
            "events_inserted": 0,
            "records_processed": 0,
            "last_record_id": expected_last,
            "cursor_version": state["cursor_version"],
            "generation_id": state["generation_id"],
        }

    if record_gap:
        LOGGER.warning(
            "Windows Event Log retention gap on %s: cursor=%s first_available=%s",
            source_id, expected_last, records[0].record_id,
        )
    if generation_reset:
        LOGGER.warning(
            "Windows Event Log record IDs reset for %s; started a new source generation",
            source_id,
        )
    return {
        "source_id": source_id,
        "channel": channel,
        "records_processed": commit["records_processed"],
        "events_inserted": commit["events_inserted"],
        "last_record_id": commit["last_record_id"],
        "generation_id": commit["generation_id"],
        "generation_reset": generation_reset,
        "record_gap_detected": record_gap,
    }


def poll_once(
    sources: list[dict[str, str]],
    *,
    horizon_seconds: int = DEFAULT_HORIZON_SECONDS,
    max_events: int = DEFAULT_MAX_EVENTS,
    max_batch_records: int = 100,
    collect_blocked_network_events: bool = False,
    reader: Callable[..., list] | None = None,
) -> dict[str, Any]:
    """Collect every configured channel, then run only Windows-scoped YAML rules."""
    if os.name != "nt" and reader is None:
        raise WindowsEventLogError(
            "Windows Event Log service requires Windows; tests may inject a reader."
        )
    if not sources:
        raise ValueError("at least one Windows Event Log source is required")
    _positive_int(horizon_seconds, "horizon_seconds", minimum=60, maximum=86400)
    _positive_int(max_events, "max_events", maximum=DEFAULT_MAX_EVENTS)
    _positive_int(max_batch_records, "max_batch_records", maximum=MAX_BATCH_RECORDS)
    if not isinstance(collect_blocked_network_events, bool):
        raise ValueError("collect_blocked_network_events must be a boolean")
    if collect_blocked_network_events and not any(
        source.get("channel") == "Security" for source in sources
    ):
        raise ValueError("blocked network events require an enabled Security channel")
    read = reader or query_event_records
    db.init_db()
    source_results: list[dict[str, Any]] = []
    source_errors: list[str] = []

    for source in sorted(sources, key=lambda item: item["source_id"]):
        try:
            result = _poll_source(
                source, max_batch_records=max_batch_records, reader=read,
                collect_blocked_network_events=collect_blocked_network_events,
            )
            source_results.append(result)
        except Exception as exc:
            LOGGER.exception("Windows source poll failed: %s", source["source_id"])
            source_results.append({
                "source_id": source["source_id"],
                "channel": source["channel"],
                "status": "error",
                "error_type": type(exc).__name__,
            })
            source_errors.append(f"{source['source_id']}: {type(exc).__name__}")

    if source_errors:
        return {
            "ok": False,
            "correlation_skipped": True,
            "reason": "one or more Windows Event Log channels failed; detection is deferred",
            "source_results": source_results,
            "source_errors": tuple(source_errors),
            "evaluation_time_utc": None,
            "events_loaded": 0,
            "findings_created": 0,
        }

    evaluation_time = datetime.now(timezone.utc)
    evaluation_us = db._timestamp_us(evaluation_time.isoformat())
    start_us = evaluation_us - (horizon_seconds + 600) * 1_000_000
    try:
        stored = get_events_for_correlation(
            start_us, evaluation_us, max_events=max_events
        )
        windows_events = [
            Event.from_dict(item["event"])
            for item in stored
            if str(item["event"]["source"]).startswith("windows_")
        ]
        all_rules = load_rules(DEFAULT_RULES)
        windows_rules = [
            rule for rule in all_rules if rule["id"].startswith("windows_")
        ]
        candidates = evaluate_candidates(
            windows_events, windows_rules, evaluation_time_utc=evaluation_time
        )
        existing = get_existing_occurrence_keys(
            candidate.occurrence_key for candidate in candidates
        )
        created_keys = {
            candidate.occurrence_key for candidate in candidates
            if candidate.occurrence_key not in existing
        }
        persisted = persist_finding_candidates(candidates)
    except (CorrelationStorageCapacityError, RuleEvaluationCapacityError) as exc:
        LOGGER.warning("Windows detection skipped due to capacity limit: %s", exc)
        return {
            "ok": False,
            "correlation_skipped": True,
            "reason": "Windows detection capacity limit exceeded; no partial findings persisted",
            "source_results": source_results,
            "evaluation_time_utc": evaluation_time.isoformat(),
            "events_loaded": 0,
            "findings_created": 0,
        }

    if any(item.get("record_gap_detected") for item in source_results):
        LOGGER.warning(
            "A Windows Event Log channel reported a retention gap; historical events may be missing."
        )
    return {
        "ok": True,
        "correlation_skipped": False,
        "reason": None,
        "source_results": source_results,
        "evaluation_time_utc": evaluation_time.isoformat(),
        "events_loaded": len(windows_events),
        "yaml_candidates": len(candidates),
        "findings_created": len(created_keys),
        "occurrences_created": persisted["created"],
        "occurrences_updated": persisted["updated"],
        "occurrences_unchanged": persisted["unchanged"],
    }


def run_forever(config_path: str | Path = DEFAULT_CONFIG) -> None:
    config = load_windows_config(config_path)
    interval = config["poll_interval_seconds"]
    LOGGER.info(
        "Mini-SOC Windows collector started: sources=%s interval=%ss",
        len(config["sources"]), interval,
    )
    while True:
        started = time.monotonic()
        try:
            result = poll_once(
                config["sources"],
                horizon_seconds=config["horizon_seconds"],
                max_events=config["max_events"],
                max_batch_records=config["max_batch_records"],
                collect_blocked_network_events=config["collect_blocked_network_events"],
            )
            if result["ok"]:
                LOGGER.info(
                    "Windows poll complete: events=%s findings=%s created=%s",
                    result["events_loaded"], result["yaml_candidates"],
                    result["findings_created"],
                )
            else:
                LOGGER.warning("Windows poll incomplete: %s", result["reason"])
        except Exception:
            LOGGER.exception("Windows poll cycle crashed; next attempt will retry")
        time.sleep(max(0.0, interval - (time.monotonic() - started)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mini-SOC: collect local Windows Security/System Event Logs."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--once", action="store_true", help="run one poll cycle and exit")
    parser.add_argument(
        "--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if os.name != "nt":
        LOGGER.error("The Windows Event Log collector can only run on Windows.")
        return 2
    try:
        config = load_windows_config(args.config)
        if args.once:
            result = poll_once(
                config["sources"],
                horizon_seconds=config["horizon_seconds"],
                max_events=config["max_events"],
                max_batch_records=config["max_batch_records"],
                collect_blocked_network_events=config["collect_blocked_network_events"],
            )
            print(yaml.safe_dump(result, allow_unicode=True, sort_keys=False))
            return 0 if result["ok"] else 1
        run_forever(args.config)
        return 0
    except KeyboardInterrupt:
        LOGGER.info("Windows collector stopped by user")
        return 0
    except Exception as exc:
        LOGGER.error("Windows collector could not start (%s): %s", type(exc).__name__, exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
