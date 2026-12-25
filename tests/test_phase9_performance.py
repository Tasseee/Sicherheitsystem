"""Performance guard for overlapping YAML and temporal detection windows."""
from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import uuid4

from detectors.correlation import correlate_events
from normalizer.schema import Event


def _event(action, when):
    return Event(
        id=str(uuid4()),
        timestamp=when.isoformat(),
        source="ssh",
        host="benchmark-host",
        user="root",
        src_ip="1.1.1.1",
        action=action,
        raw=f"{action} at {when.isoformat()}",
    )


def test_sliding_correlation_handles_many_overlapping_triggers():
    base = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    events = [
        _event("login_failed", base + timedelta(seconds=index))
        for index in range(600)
    ]
    events.extend(
        _event("login_success", base + timedelta(seconds=300 + index))
        for index in range(250)
    )
    evaluation = base + timedelta(seconds=600)

    started = perf_counter()
    candidates = correlate_events(events, evaluation, horizon_seconds=3600)
    elapsed = perf_counter() - started

    assert len(candidates) > 0
    assert len(candidates) <= 10_000
    # This is deliberately generous to avoid machine-speed flakes while catching
    # a regression to a full-group scan for every trigger.
    assert elapsed < 10.0
