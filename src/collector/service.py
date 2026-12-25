"""Poll-cycle orchestration for the real local auth-log pipeline."""
from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from detectors.correlation import (
    MAX_EVENTS_PER_RUN,
    CorrelationCapacityError,
    correlate_events,
)
from detectors.engine import RuleEvaluationCapacityError, evaluate_candidates, load_rules
from normalizer.schema import Event
from storage import db, phase9
from storage.correlation import (
    CorrelationStorageCapacityError,
    get_events_for_correlation,
    get_existing_occurrence_keys,
    persist_finding_candidates,
)
from collector.cursor import collect_since_cursor, default_rotation_candidates

LOGGER = logging.getLogger("mini_soc.collector")
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPOSITORY_ROOT / "config" / "sources.yaml"
DEFAULT_RULES = REPOSITORY_ROOT / "src" / "detectors" / "rules.yaml"
DEFAULT_MAX_EVENTS = MAX_EVENTS_PER_RUN
DEFAULT_POLL_INTERVAL = 10
DEFAULT_HORIZON_SECONDS = 3600


class SourcePollError(RuntimeError):
    """At least one configured source failed, so correlation must be skipped."""


def _positive_int(value: Any, name: str, *, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must not exceed {maximum}")
    return value


def validate_sources_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("configuration root must be a mapping")
    allowed = {
        "sources", "poll_interval_seconds", "horizon_seconds",
        "max_events", "telegram_alerts",
    }
    unknown = set(config).difference(allowed)
    if unknown:
        raise ValueError(f"unknown configuration keys: {', '.join(sorted(unknown))}")

    raw_sources = config.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ValueError("configuration must contain a non-empty sources list")

    sources: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_sources):
        if not isinstance(raw, dict):
            raise ValueError(f"sources[{index}] must be a mapping")
        allowed_source = {"source_id", "path", "enabled", "rotation_candidates"}
        extra = set(raw).difference(allowed_source)
        if extra:
            raise ValueError(
                f"sources[{index}] has unknown keys: {', '.join(sorted(extra))}"
            )
        source_id = raw.get("source_id")
        path = raw.get("path")
        enabled = raw.get("enabled", True)
        if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 256:
            raise ValueError(f"sources[{index}].source_id must be a non-empty string")
        if source_id in seen_ids:
            raise ValueError(f"duplicate source_id: {source_id}")
        seen_ids.add(source_id)
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"sources[{index}].path must be a non-empty string")
        path = str(Path(path).expanduser())
        if not isinstance(enabled, bool):
            raise ValueError(f"sources[{index}].enabled must be a boolean")
        raw_candidates = raw.get("rotation_candidates")
        if raw_candidates is None or raw_candidates == []:
            candidates = default_rotation_candidates(path)
        elif (
            isinstance(raw_candidates, list)
            and all(isinstance(item, str) and item.strip() for item in raw_candidates)
            and len(set(raw_candidates)) == len(raw_candidates)
        ):
            candidates = [str(Path(item).expanduser()) for item in raw_candidates]
        else:
            raise ValueError(
                f"sources[{index}].rotation_candidates must be a list of unique non-empty paths"
            )
        if enabled:
            sources.append({
                "source_id": source_id,
                "path": path,
                "rotation_candidates": candidates,
            })

    if not sources:
        raise ValueError("at least one source must be enabled")

    poll_interval = _positive_int(
        config.get("poll_interval_seconds", DEFAULT_POLL_INTERVAL),
        "poll_interval_seconds",
        maximum=3600,
    )
    horizon = _positive_int(
        config.get("horizon_seconds", DEFAULT_HORIZON_SECONDS),
        "horizon_seconds",
        maximum=86400,
    )
    if horizon < 60:
        raise ValueError("horizon_seconds must be at least 60")
    max_events = _positive_int(
        config.get("max_events", DEFAULT_MAX_EVENTS),
        "max_events",
        maximum=MAX_EVENTS_PER_RUN,
    )
    telegram_alerts = config.get("telegram_alerts", False)
    if not isinstance(telegram_alerts, bool):
        raise ValueError("telegram_alerts must be a boolean")

    return {
        "sources": sorted(sources, key=lambda source: source["source_id"]),
        "poll_interval_seconds": poll_interval,
        "horizon_seconds": horizon,
        "max_events": max_events,
        "telegram_alerts": telegram_alerts,
    }


def load_sources_config(path: str | Path = DEFAULT_CONFIG) -> dict[str, Any]:
    config_path = Path(path).expanduser()
    try:
        with config_path.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Configuration file not found: {config_path}. "
            "Copy config/sources.example.yaml to config/sources.yaml and set your log path."
        ) from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid YAML configuration: {config_path}") from exc
    return validate_sources_config(raw)


def _audit_source(
    source: dict[str, Any],
    event_type: str,
    *,
    generation_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        phase9.add_audit_entry(
            source["source_id"],
            event_type,
            generation_id=generation_id,
            details=details or {},
        )
    except Exception:
        LOGGER.exception("Could not write audit entry for source %s", source["source_id"])


def _poll_one_source(source: dict[str, Any]) -> dict[str, Any]:
    source_id = source["source_id"]
    path = Path(source["path"]).expanduser()
    rotation_candidates = [
        str(Path(candidate).expanduser())
        for candidate in source["rotation_candidates"]
    ]
    phase9.register_log_source(
        source_id,
        str(path),
        rotation_candidates,
    )
    if not path.is_file():
        raise FileNotFoundError(f"log source is not a regular file: {path}")
    # Opening here verifies permissions before the cursor collector mutates source state.
    with path.open("rb"):
        pass

    result = collect_since_cursor(
        source_id,
        str(path),
        rotation_candidates=rotation_candidates,
    )
    active = result.get("active")
    if not isinstance(active, dict):
        raise SourcePollError(f"source {source_id} has no readable active generation")
    if active.get("deferred"):
        raise SourcePollError(
            f"source {source_id} changed while being read; its cursor was not advanced"
        )
    draining = result.get("draining", [])
    inserted_total = int(active.get("inserted", 0)) + sum(
        int(item.get("inserted", 0)) for item in draining
    )
    reused_total = int(active.get("reused", 0)) + sum(
        int(item.get("reused", 0)) for item in draining
    )
    result["poll_totals"] = {
        "inserted": inserted_total,
        "reused": reused_total,
        "draining_generations": len(draining),
    }
    _audit_source(
        source,
        "poll_success",
        generation_id=result.get("active_generation_id"),
        details={
            **result["poll_totals"],
            "active_byte_offset": int(active.get("new_byte_offset", 0)),
        },
    )
    return result


def poll_once(
    sources: list[dict[str, Any]],
    *,
    horizon_seconds: int = DEFAULT_HORIZON_SECONDS,
    max_events: int = DEFAULT_MAX_EVENTS,
    telegram_alerts: bool = False,
) -> dict[str, Any]:
    """Ingest every configured source, then correlate once at a shared UTC time.

    If any source fails, all already committed ingestion remains available for the
    next attempt, but this cycle deliberately skips both detector pipelines.
    """
    sources = sorted(sources, key=lambda source: source["source_id"])
    if not sources:
        raise ValueError("at least one source is required")
    _positive_int(horizon_seconds, "horizon_seconds", maximum=86400)
    if horizon_seconds < 60:
        raise ValueError("horizon_seconds must be at least 60")
    _positive_int(max_events, "max_events", maximum=MAX_EVENTS_PER_RUN)

    db.init_db()
    source_results: list[dict[str, Any]] = []
    source_errors: list[str] = []

    for source in sources:
        try:
            result = _poll_one_source(source)
            active = result["active"]
            source_results.append({
                "source_id": source["source_id"],
                "inserted": int(result["poll_totals"]["inserted"]),
                "reused": int(result["poll_totals"]["reused"]),
                "new_byte_offset": int(active.get("new_byte_offset", 0)),
                "status": "ok",
            })
        except Exception as exc:
            message = f"{source['source_id']}: {type(exc).__name__}"
            source_errors.append(message)
            _audit_source(
                source,
                "poll_error",
                details={"error_type": type(exc).__name__},
            )
            LOGGER.exception("Source poll failed: %s", source["source_id"])
            source_results.append({
                "source_id": source["source_id"],
                "status": "error",
                "error_type": type(exc).__name__,
            })

    if source_errors:
        return {
            "ok": False,
            "correlation_skipped": True,
            "reason": "one or more sources failed; correlation is deferred",
            "source_results": source_results,
            "source_errors": tuple(source_errors),
            "evaluation_time_utc": None,
            "events_loaded": 0,
            "yaml_findings_created": 0,
            "temporal_findings_created": 0,
        }

    # One single evaluation time is captured only after every source completed.
    evaluation_time = datetime.now(timezone.utc)
    evaluation_us = db._timestamp_us(evaluation_time.isoformat())
    load_start_us = evaluation_us - (horizon_seconds + 600) * 1_000_000

    try:
        stored_events = get_events_for_correlation(
            load_start_us,
            evaluation_us,
            max_events=max_events,
        )
        events = [Event.from_dict(item["event"]) for item in stored_events]
        rules = load_rules(DEFAULT_RULES)
        yaml_candidates = evaluate_candidates(
            events, rules, evaluation_time_utc=evaluation_time
        )
        temporal_candidates = correlate_events(
            stored_events,
            evaluation_time,
            horizon_seconds=horizon_seconds,
        )
        candidates = [*yaml_candidates, *temporal_candidates]

        # Determine which occurrences are new before the atomic upsert. Telegram
        # is deliberately opt-in and remains best-effort without a persistent outbox.
        existing_keys = get_existing_occurrence_keys(
            candidate.occurrence_key for candidate in candidates
        )
        new_candidates = [
            candidate for candidate in candidates
            if candidate.occurrence_key not in existing_keys
        ]
        persisted = persist_finding_candidates(candidates)
    except (
        CorrelationStorageCapacityError,
        CorrelationCapacityError,
        RuleEvaluationCapacityError,
    ) as exc:
        for source in sources:
            _audit_source(
                source,
                "correlation_capacity_error",
                details={"error_type": type(exc).__name__, "message": str(exc)[:300]},
            )
        LOGGER.warning("Correlation skipped due to capacity limit: %s", exc)
        return {
            "ok": False,
            "correlation_skipped": True,
            "reason": "capacity limit exceeded; no correlation findings were persisted",
            "source_results": source_results,
            "evaluation_time_utc": evaluation_time.isoformat(),
            "events_loaded": 0,
            "yaml_findings_created": 0,
            "temporal_findings_created": 0,
        }
    except Exception as exc:
        for source in sources:
            _audit_source(
                source,
                "correlation_error",
                details={"error_type": type(exc).__name__},
            )
        LOGGER.exception("Correlation cycle failed")
        return {
            "ok": False,
            "correlation_skipped": True,
            "reason": f"correlation failed ({type(exc).__name__})",
            "source_results": source_results,
            "evaluation_time_utc": evaluation_time.isoformat(),
            "events_loaded": 0,
            "yaml_findings_created": 0,
            "temporal_findings_created": 0,
        }

    yaml_keys = {candidate.occurrence_key for candidate in yaml_candidates}
    temporal_keys = {candidate.occurrence_key for candidate in temporal_candidates}
    yaml_created = sum(1 for candidate in candidates if candidate.occurrence_key in yaml_keys)
    created_total = persisted["created"]
    temporal_created = max(0, created_total - min(created_total, len(yaml_candidates)))
    # created_total may include both kinds. Count exact newly-created candidates
    # by checking the pre-commit absence set and each candidate's source list.
    new_keys = {candidate.occurrence_key for candidate in new_candidates}
    yaml_created = len(new_keys.intersection(yaml_keys))
    temporal_created = len(new_keys.intersection(temporal_keys))

    telegram_sent = 0
    telegram_failed = 0
    if telegram_alerts and os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        from alerter.telegram import send_finding

        for candidate in new_candidates:
            if send_finding(candidate.finding):
                telegram_sent += 1
            else:
                telegram_failed += 1
        for source in sources:
            if telegram_sent or telegram_failed:
                _audit_source(
                    source,
                    "telegram_delivery_summary",
                    details={"sent": telegram_sent, "failed": telegram_failed},
                )

    for source in sources:
        _audit_source(
            source,
            "correlation_success",
            details={
                "events_loaded": len(stored_events),
                "yaml_candidates": len(yaml_candidates),
                "temporal_candidates": len(temporal_candidates),
                "occurrences_created": persisted["created"],
                "occurrences_updated": persisted["updated"],
                "occurrences_unchanged": persisted["unchanged"],
            },
        )

    return {
        "ok": True,
        "correlation_skipped": False,
        "reason": None,
        "source_results": source_results,
        "evaluation_time_utc": evaluation_time.isoformat(),
        "events_loaded": len(stored_events),
        "yaml_candidates": len(yaml_candidates),
        "temporal_candidates": len(temporal_candidates),
        "yaml_findings_created": yaml_created,
        "temporal_findings_created": temporal_created,
        "occurrences_created": persisted["created"],
        "occurrences_updated": persisted["updated"],
        "occurrences_unchanged": persisted["unchanged"],
        "telegram_sent": telegram_sent,
        "telegram_failed": telegram_failed,
    }


def run_forever(config_path: str | Path = DEFAULT_CONFIG) -> None:
    config = load_sources_config(config_path)
    interval = config["poll_interval_seconds"]
    LOGGER.info(
        "Mini-SOC collector started with %s source(s), interval=%ss, horizon=%ss",
        len(config["sources"]), interval, config["horizon_seconds"],
    )
    while True:
        started = time.monotonic()
        try:
            result = poll_once(
                config["sources"],
                horizon_seconds=config["horizon_seconds"],
                max_events=config["max_events"],
                telegram_alerts=config["telegram_alerts"],
            )
            if result["ok"]:
                LOGGER.info(
                    "Poll complete: events=%s YAML=%s temporal=%s created=%s updated=%s",
                    result["events_loaded"],
                    result["yaml_candidates"],
                    result["temporal_candidates"],
                    result["occurrences_created"],
                    result["occurrences_updated"],
                )
            else:
                LOGGER.warning("Poll incomplete: %s", result["reason"])
        except Exception:
            # Keep the service alive after transient database or filesystem errors.
            LOGGER.exception("Poll cycle crashed; next attempt will retry")
        elapsed = time.monotonic() - started
        time.sleep(max(0.0, interval - elapsed))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mini-SOC: ingest local auth logs and evaluate security detections."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--once", action="store_true", help="run one poll cycle and exit")
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_sources_config(args.config)
        if args.once:
            result = poll_once(
                config["sources"],
                horizon_seconds=config["horizon_seconds"],
                max_events=config["max_events"],
                telegram_alerts=config["telegram_alerts"],
            )
            print(yaml.safe_dump(result, allow_unicode=True, sort_keys=False))
            return 0 if result["ok"] else 1
        run_forever(args.config)
        return 0
    except KeyboardInterrupt:
        LOGGER.info("Mini-SOC collector stopped by user")
        return 0
    except Exception as exc:
        LOGGER.error("Mini-SOC could not start (%s): %s", type(exc).__name__, exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
