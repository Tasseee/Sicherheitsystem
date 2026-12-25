"""Optional, host-local Isolation-Forest anomaly scoring for Mini-SOC events.

This component detects unusual event volume/diversity patterns, not intent or attacks.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Optional, Sequence

from sklearn.ensemble import IsolationForest

from normalizer.schema import Event, Finding

FEATURE_NAMES = (
    "event_count",
    "login_failed_count",
    "login_success_count",
    "sudo_count",
    "user_added_count",
    "distinct_user_count",
    "distinct_src_ip_count",
    "login_failure_ratio",
)

_DEFAULT_WINDOW_SECONDS = 300
_MIN_BASELINE_WINDOWS = 30
_MIN_VARIABLE_COLUMNS = 3
_THIN_THRESHOLD = 100
_DEFAULT_CONTAMINATION = 0.05
_RANDOM_STATE = 42
_N_ESTIMATORS = 100
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class FeatureWindow:
    host: str
    window_start: int
    window_end: int
    event_count: int
    features: tuple[float, ...]


@dataclass(frozen=True)
class FeatureBuildResult:
    windows: tuple[FeatureWindow, ...]
    skipped_invalid_events: int
    deduplicated_event_repeats: int
    conflict_event_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeatureDeviation:
    feature_name: str
    value: float
    baseline_median: float
    baseline_mad: float
    robust_deviation: Optional[float]


@dataclass(frozen=True)
class HostBaselineInfo:
    host: str
    status: str
    model: Any
    training_window_count: int
    variable_feature_columns: int
    baseline_start: Optional[int]
    baseline_end: Optional[int]
    contamination: float
    feature_medians: tuple[float, ...] = ()
    feature_mads: tuple[float, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class BaselineTrainingResult:
    host_infos: Mapping[str, HostBaselineInfo]
    contamination: float


@dataclass(frozen=True)
class AnomalyResult:
    """Score = -sklearn decision_function; values > 0.0 are anomalous.
    The public 0.0 threshold is applied after negation. contamination calibrates
    scikit-learn's internal offset and does not change this public threshold.
    """
    host: str
    window_start: int
    window_end: int
    event_count: int
    is_anomaly: Optional[bool]
    anomaly_score: Optional[float]
    decision_threshold: float
    features: tuple[float, ...]
    baseline_status: str
    baseline_window_count: int
    variable_feature_columns: int
    contamination: float
    feature_deviations: tuple[FeatureDeviation, ...] = ()
    reason: str = ""


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("invalid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp requires an explicit timezone offset")
    return parsed.astimezone(timezone.utc)


def _epoch_microseconds(value: datetime) -> int:
    delta = value - _EPOCH
    return ((delta.days * 86400 + delta.seconds) * 1_000_000) + delta.microseconds


def _normalise_event(raw: Any) -> tuple[Event, datetime, dict[str, Any]]:
    if isinstance(raw, Event):
        event = raw
    elif isinstance(raw, Mapping):
        event = Event.from_dict(dict(raw))
    else:
        raise TypeError("event must be Event or mapping")
    event.validate()
    host = event.host.strip()
    if not host:
        raise ValueError("host must not be empty or whitespace")
    timestamp = _parse_timestamp(event.timestamp)
    normal = {
        "id": event.id,
        "timestamp": timestamp.isoformat(),
        "source": event.source,
        "host": host,
        "action": event.action,
        "raw": event.raw,
        "user": event.user,
        "src_ip": event.src_ip,
    }
    return event, timestamp, normal


def _validate_feature_window(window: FeatureWindow) -> None:
    if not isinstance(window, FeatureWindow):
        raise TypeError("windows must contain FeatureWindow instances")
    if not isinstance(window.host, str) or not window.host.strip():
        raise ValueError("feature window host must be non-empty")
    if window.host != window.host.strip():
        raise ValueError("feature window host must be canonical (trimmed)")
    for name, value in (
        ("window_start", window.window_start),
        ("window_end", window.window_end),
        ("event_count", window.event_count),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    if window.window_end <= window.window_start:
        raise ValueError("window_end must be after window_start")
    if window.event_count < 1:
        raise ValueError("event_count must be positive")
    if not isinstance(window.features, (tuple, list)) or len(window.features) != len(FEATURE_NAMES):
        raise ValueError("features must contain exactly eight values")
    values: list[float] = []
    for value in window.features:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("feature values must be numeric")
        val = float(value)
        if not math.isfinite(val):
            raise ValueError("feature values must be finite")
        values.append(val)
    if values[0] != float(window.event_count):
        raise ValueError("event_count must equal features[0]")
    for idx, name in enumerate(FEATURE_NAMES[1:5], start=1):
        if values[idx] < 0 or not values[idx].is_integer():
            raise ValueError(f"{name} must be a non-negative integer")
        if values[idx] > window.event_count:
            raise ValueError(f"{name} cannot exceed event_count")
    # Distinct counts are also bounded by the number of source events.
    for idx, name in ((5, "distinct_user_count"), (6, "distinct_src_ip_count")):
        if values[idx] < 0 or not values[idx].is_integer():
            raise ValueError(f"{name} must be a non-negative integer")
        if values[idx] > window.event_count:
            raise ValueError(f"{name} cannot exceed event_count")
    if sum(values[1:5]) > window.event_count:
        raise ValueError("action counters cannot exceed event_count")
    if not 0.0 <= values[7] <= 1.0:
        raise ValueError("login_failure_ratio must be within [0, 1]")
    denominator = values[1] + values[2]
    expected_ratio = values[1] / denominator if denominator else 0.0
    if not math.isclose(values[7], expected_ratio, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("login_failure_ratio does not match login counters")


def _validate_window_groups(
    windows: Sequence[FeatureWindow], *, label: str
) -> dict[str, list[FeatureWindow]]:
    by_host: dict[str, list[FeatureWindow]] = {}
    for window in windows:
        _validate_feature_window(window)
        by_host.setdefault(window.host, []).append(window)
    for host, host_windows in by_host.items():
        ordered = sorted(host_windows, key=lambda item: (item.window_start, item.window_end))
        duration = ordered[0].window_end - ordered[0].window_start
        previous_end: Optional[int] = None
        for item in ordered:
            if item.window_end - item.window_start != duration:
                raise ValueError(f"{label} windows for host {host!r} have inconsistent durations")
            if previous_end is not None and item.window_start < previous_end:
                raise ValueError(f"{label} windows for host {host!r} overlap or duplicate")
            previous_end = item.window_end
        by_host[host] = ordered
    return by_host


def build_feature_windows(
    events: Iterable[Any],
    window_seconds: int = _DEFAULT_WINDOW_SECONDS,
) -> FeatureBuildResult:
    """Build deterministic, non-empty per-host UTC windows using [start, end)."""
    if isinstance(window_seconds, bool) or not isinstance(window_seconds, int) or window_seconds <= 0:
        raise ValueError("window_seconds must be a positive integer (bool is not allowed)")

    seen: dict[str, dict[str, Any]] = {}
    buckets: dict[tuple[str, int], list[dict[str, Any]]] = {}
    skipped = 0
    deduplicated = 0
    conflicts: set[str] = set()
    width_us = window_seconds * 1_000_000

    for raw in events:
        try:
            _, timestamp, normal = _normalise_event(raw)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            skipped += 1
            continue
        event_id = normal["id"]
        if event_id in seen:
            if seen[event_id] != normal:
                conflicts.add(event_id)
            else:
                deduplicated += 1
            continue
        seen[event_id] = normal
        micros = _epoch_microseconds(timestamp)
        start_us = (micros // width_us) * width_us
        start_seconds = start_us // 1_000_000
        buckets.setdefault((normal["host"], start_seconds), []).append(normal)

    if conflicts:
        raise ValueError(f"Conflicting event content for event IDs: {sorted(conflicts)}")

    windows: list[FeatureWindow] = []
    for (host, start), records in sorted(buckets.items()):
        failed = sum(record["action"] == "login_failed" for record in records)
        success = sum(record["action"] == "login_success" for record in records)
        users = {
            record["user"].strip()
            for record in records
            if isinstance(record["user"], str) and record["user"].strip()
        }
        ips = {
            record["src_ip"].strip()
            for record in records
            if isinstance(record["src_ip"], str) and record["src_ip"].strip()
        }
        denom = failed + success
        features = (
            float(len(records)),
            float(failed),
            float(success),
            float(sum(r["action"] == "sudo_command" for r in records)),
            float(sum(r["action"] == "user_added" for r in records)),
            float(len(users)),
            float(len(ips)),
            float(failed / denom if denom else 0.0),
        )
        windows.append(FeatureWindow(host, start, start + window_seconds, len(records), features))

    return FeatureBuildResult(tuple(windows), skipped, deduplicated, tuple())


def _baseline_stats(
    windows: Sequence[FeatureWindow],
) -> tuple[tuple[float, ...], tuple[float, ...], int]:
    medians: list[float] = []
    mads: list[float] = []
    variable = 0
    for idx in range(len(FEATURE_NAMES)):
        column = [float(window.features[idx]) for window in windows]
        if len(set(column)) >= 2:
            variable += 1
        med = float(median(column))
        mad = float(median([abs(value - med) for value in column]))
        medians.append(med)
        mads.append(mad)
    return tuple(medians), tuple(mads), variable


def train_baselines(
    baseline_windows: Sequence[FeatureWindow],
    contamination: float = _DEFAULT_CONTAMINATION,
) -> BaselineTrainingResult:
    """Train one independent IsolationForest per host using baseline windows only."""
    if isinstance(contamination, bool) or not isinstance(contamination, (int, float)):
        raise ValueError("contamination must be a finite number in (0, 0.5]")
    contam = float(contamination)
    if not math.isfinite(contam) or not (0.0 < contam <= 0.5):
        raise ValueError("contamination must be a finite number in (0, 0.5]")
    by_host = _validate_window_groups(tuple(baseline_windows), label="baseline")
    host_infos: dict[str, HostBaselineInfo] = {}

    for host, host_windows in sorted(by_host.items()):
        count = len(host_windows)
        medians, mads, variable = _baseline_stats(host_windows)
        start, end = host_windows[0].window_start, host_windows[-1].window_end
        if count < _MIN_BASELINE_WINDOWS:
            status, model, reason = (
                "baseline_insufficient",
                None,
                f"{count} baseline windows; minimum is {_MIN_BASELINE_WINDOWS}",
            )
        elif variable < _MIN_VARIABLE_COLUMNS:
            status, model, reason = (
                "baseline_low_diversity",
                None,
                f"{variable} variable feature columns; minimum is {_MIN_VARIABLE_COLUMNS}",
            )
        else:
            status = "baseline_thin" if count < _THIN_THRESHOLD else "baseline_ready"
            model = IsolationForest(
                n_estimators=_N_ESTIMATORS,
                contamination=contam,
                random_state=_RANDOM_STATE,
            )
            model.fit([[float(value) for value in window.features] for window in host_windows])
            reason = "" if status == "baseline_ready" else "30–99 baseline windows: low-confidence scoring"
        host_infos[host] = HostBaselineInfo(
            host=host,
            status=status,
            model=model,
            training_window_count=count,
            variable_feature_columns=variable,
            baseline_start=start,
            baseline_end=end,
            contamination=contam,
            feature_medians=medians,
            feature_mads=mads,
            reason=reason,
        )
    return BaselineTrainingResult(MappingProxyType(host_infos), contam)


def _feature_deviations(
    window: FeatureWindow, info: HostBaselineInfo
) -> tuple[FeatureDeviation, ...]:
    result: list[FeatureDeviation] = []
    for name, value, med, mad in zip(
        FEATURE_NAMES, window.features, info.feature_medians, info.feature_mads
    ):
        # MAD=0 means no meaningful robust scale can be estimated; do not fabricate one.
        robust = ((float(value) - med) / (1.4826 * mad)) if mad > 0 else None
        result.append(FeatureDeviation(name, float(value), med, mad, robust))
    return tuple(result)


def score_windows(
    scoring_windows: Sequence[FeatureWindow],
    trained_baselines: BaselineTrainingResult,
) -> list[AnomalyResult]:
    """Score only later windows; model fitting is never performed here.

    anomaly_score = -IsolationForest.decision_function(X): higher values are
    more anomalous and the public decision threshold is 0.0 after negation.
    The contamination parameter calibrates scikit-learn's internal offset;
    it is not an attack probability and does not change the public threshold.
    """
    if not isinstance(trained_baselines, BaselineTrainingResult):
        raise TypeError("trained_baselines must be BaselineTrainingResult")
    by_host = _validate_window_groups(tuple(scoring_windows), label="scoring")
    for host, host_windows in by_host.items():
        info = trained_baselines.host_infos.get(host)
        if info and info.baseline_end is not None and host_windows[0].window_start < info.baseline_end:
            raise ValueError(
                f"Temporal leakage for host {host!r}: baseline ends at {info.baseline_end}, "
                f"scoring starts at {host_windows[0].window_start}"
            )

    results: list[AnomalyResult] = []
    for window in tuple(scoring_windows):
        info = trained_baselines.host_infos.get(window.host)
        if info is None:
            results.append(
                AnomalyResult(
                    window.host,
                    window.window_start,
                    window.window_end,
                    window.event_count,
                    None,
                    None,
                    0.0,
                    tuple(window.features),
                    "baseline_insufficient",
                    0,
                    0,
                    trained_baselines.contamination,
                    reason="no baseline supplied for host",
                )
            )
            continue
        if info.model is None:
            results.append(
                AnomalyResult(
                    window.host,
                    window.window_start,
                    window.window_end,
                    window.event_count,
                    None,
                    None,
                    0.0,
                    tuple(window.features),
                    info.status,
                    info.training_window_count,
                    info.variable_feature_columns,
                    trained_baselines.contamination,
                    reason=info.reason,
                )
            )
            continue
        raw_decision = float(
            info.model.decision_function([[float(v) for v in window.features]])[0]
        )
        score = -raw_decision  # larger => more anomalous; threshold 0.0
        results.append(
            AnomalyResult(
                window.host,
                window.window_start,
                window.window_end,
                window.event_count,
                score > 0.0,
                score,
                0.0,
                tuple(window.features),
                info.status,
                info.training_window_count,
                info.variable_feature_columns,
                trained_baselines.contamination,
                _feature_deviations(window, info),
                "",
            )
        )
    return results


def to_findings(results: Sequence[AnomalyResult]) -> list[Finding]:
    """Convert anomalies into the existing Finding contract without claiming intent."""
    findings: list[Finding] = []
    for result in results:
        if result.is_anomaly is not True or result.baseline_status in {
            "baseline_insufficient",
            "baseline_low_diversity",
        }:
            continue
        severity = "low" if result.baseline_status == "baseline_thin" else "medium"
        ranked = sorted(
            (
                item
                for item in result.feature_deviations
                if item.robust_deviation is not None
            ),
            key=lambda item: abs(item.robust_deviation or 0.0),
            reverse=True,
        )[:3]
        deviations = ", ".join(
            f"{item.feature_name}={item.value:g} "
            f"(Baseline-Median={item.baseline_median:g}, "
            f"robuste Abweichung={item.robust_deviation:+.2f})"
            for item in ranked
        ) or "keine robuste Skala für Feature-Abweichungen verfügbar"
        detected_at = datetime.fromtimestamp(
            result.window_end, tz=timezone.utc
        ).isoformat()
        finding = Finding(
            rule_id="isolation_forest_anomaly",
            detected_at=detected_at,
            severity=severity,
            description=(
                f"Ungewöhnliches Event-Muster auf Host {result.host} im UTC-Fenster "
                f"[{result.window_start}, {result.window_end}); "
                f"anomaly_score={result.anomaly_score:.6f} "
                f"(höher = auffälliger, Schwelle={result.decision_threshold:.1f}); "
                f"auffällige Merkmale: {deviations}. "
                "Keine Aussage über Absicht oder Angriff."
            ),
            event_count=result.event_count,
        )
        finding.validate()
        findings.append(finding)
    return findings
