from __future__ import annotations

from uuid import uuid4

import pytest

from detectors.anomaly import (
    FEATURE_NAMES,
    FeatureWindow,
    build_feature_windows,
    score_windows,
    to_findings,
    train_baselines,
)


def make_event(
    *, host="host1", ts="2024-01-01T00:00:00+00:00",
    action="login_failed", user=None, src_ip=None, eid=None, raw="sample"
):
    return {
        "id": eid or str(uuid4()),
        "timestamp": ts,
        "source": "test",
        "host": host,
        "action": action,
        "raw": raw,
        "user": user,
        "src_ip": src_ip,
    }


def make_windows(host, count, base_ts=0, step=300, vary=True):
    windows = []
    for i in range(count):
        if vary:
            failed = float(2 + (i % 3))
            success = float(3 + (i % 4))
            feats = (
                float(15 + (i % 5)),
                failed,
                success,
                float(i % 2),
                float((i + 1) % 2),
                float(2 + (i % 3)),
                float(1 + (i % 2)),
                failed / (failed + success),
            )
        else:
            feats = (10.0, 2.0, 3.0, 1.0, 0.0, 2.0, 1.0, 0.4)
        start = base_ts + i * step
        windows.append(
            FeatureWindow(host, start, start + step, int(feats[0]), feats)
        )
    return windows


def test_feature_vector_exact_eight_values():
    events = [
        make_event(action="login_failed", user="alice", src_ip="10.0.0.1"),
        make_event(action="login_failed", user="bob", src_ip="10.0.0.2"),
        make_event(action="login_success", user="alice", src_ip="10.0.0.1"),
        make_event(action="sudo_command", user="alice", src_ip="10.0.0.1"),
        make_event(action="user_added", user="charlie", src_ip="10.0.0.3"),
        make_event(action="unknown", user="dave", src_ip="10.0.0.4"),
    ]
    result = build_feature_windows(events)
    assert len(result.windows) == 1
    assert FEATURE_NAMES == (
        "event_count",
        "login_failed_count",
        "login_success_count",
        "sudo_count",
        "user_added_count",
        "distinct_user_count",
        "distinct_src_ip_count",
        "login_failure_ratio",
    )
    assert result.windows[0].features == pytest.approx((6, 2, 1, 1, 1, 4, 4, 2 / 3))


def test_missing_empty_whitespace_optional_values_are_not_distinct():
    events = [
        make_event(user=None, src_ip=None),
        make_event(user="", src_ip=""),
        make_event(user="   ", src_ip="  "),
        make_event(user=" alice ", src_ip=" 10.0.0.1 "),
    ]
    features = build_feature_windows(events).windows[0].features
    assert features[5] == 1
    assert features[6] == 1


def test_unknown_only_contributes_to_event_count():
    features = build_feature_windows(
        [make_event(action="unknown") for _ in range(5)]
    ).windows[0].features
    assert features == (5.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def test_half_open_boundary_uses_real_utc_epoch():
    events = [
        make_event(ts="2024-01-01T00:04:59+00:00"),
        make_event(ts="2024-01-01T00:05:00+00:00"),
    ]
    starts = [w.window_start for w in build_feature_windows(events).windows]
    assert starts == [1704067200, 1704067500]


def test_offsets_normalise_same_instant_to_same_window():
    events = [
        make_event(ts="2024-01-01T01:00:00+01:00"),
        make_event(ts="2024-01-01T00:00:00+00:00"),
    ]
    result = build_feature_windows(events)
    assert len(result.windows) == 1
    assert result.windows[0].window_start == 1704067200


def test_identical_event_id_is_deduplicated():
    eid = str(uuid4())
    event = make_event(eid=eid)
    result = build_feature_windows([event, dict(event)])
    assert result.windows[0].event_count == 1
    assert result.deduplicated_event_repeats == 1


@pytest.mark.parametrize(
    "changed",
    [
        {"action": "login_success"},
        {"raw": "different"},
        {"source": "other"},
        {"timestamp": "2024-01-01T01:00:00+01:00"},
    ],
)
def test_same_id_with_conflicting_content_is_rejected(changed):
    eid = str(uuid4())
    first = make_event(eid=eid)
    second = {**first, **changed}
    # Offset-only timestamp representation is the same instant, intentionally equivalent.
    if "timestamp" in changed:
        result = build_feature_windows([first, second])
        assert result.deduplicated_event_repeats == 1
    else:
        with pytest.raises(ValueError, match="Conflicting event content"):
            build_feature_windows([first, second])


def test_invalid_contract_events_are_counted_as_skipped():
    invalid_id = {
        **make_event(),
        "id": "00000000-0000-1000-8000-000000000000",
    }
    events = [
        make_event(host=""),
        make_event(ts="bad"),
        make_event(ts="2024-01-01T00:00:00"),
        make_event(action="bad_action"),
        {k: v for k, v in make_event().items() if k != "raw"},
        invalid_id,
        make_event(),
    ]
    result = build_feature_windows(events)
    assert result.skipped_invalid_events == 6
    assert len(result.windows) == 1


def test_bool_and_nonpositive_window_durations_rejected():
    for invalid in (True, False, 0, -1, 1.5):
        with pytest.raises(ValueError):
            build_feature_windows([], window_seconds=invalid)


def test_insufficient_baseline_is_not_scored_or_finding_created():
    trained = train_baselines(make_windows("h1", 29))
    assert trained.host_infos["h1"].status == "baseline_insufficient"
    scoring = make_windows("h1", 1, base_ts=29 * 300)
    result = score_windows(scoring, trained)[0]
    assert result.is_anomaly is None
    assert to_findings([result]) == []


def test_low_feature_diversity_blocks_model():
    trained = train_baselines(make_windows("h1", 40, vary=False))
    info = trained.host_infos["h1"]
    assert info.status == "baseline_low_diversity"
    assert info.model is None


def test_baseline_with_30_to_99_windows_is_thin_and_finding_severity_low():
    trained = train_baselines(make_windows("h1", 50))
    assert trained.host_infos["h1"].status == "baseline_thin"
    # Exercise the real scoring -> Finding conversion path, not a fabricated result.
    extreme = FeatureWindow(
        "h1", 50 * 300, 51 * 300, 50,
        (50.0, 15.0, 2.0, 10.0, 3.0, 12.0, 5.0, 15 / 17),
    )
    result = score_windows([extreme], trained)[0]
    assert result.is_anomaly is True
    finding = to_findings([result])[0]
    assert finding.severity == "low"
    finding.validate()


def test_hosts_get_independent_models_and_stats():
    baseline = make_windows("h1", 100) + make_windows(
        "h2", 100, base_ts=1_000_000
    )
    trained = train_baselines(baseline)
    assert set(trained.host_infos) == {"h1", "h2"}
    assert trained.host_infos["h1"].model is not trained.host_infos["h2"].model
    result = score_windows(
        make_windows("h1", 1, base_ts=100 * 300), trained
    )[0]
    assert result.baseline_status == "baseline_ready"
    assert len(result.feature_deviations) == 8


def test_scoring_before_or_overlapping_baseline_is_rejected():
    trained = train_baselines(make_windows("h1", 40))
    overlap = make_windows("h1", 1, base_ts=39 * 300)
    with pytest.raises(ValueError, match="Temporal leakage"):
        score_windows(overlap, trained)


def test_scoring_windows_must_not_overlap_each_other():
    trained = train_baselines(make_windows("h1", 40))
    window = make_windows("h1", 1, base_ts=40 * 300)[0]
    duplicate = FeatureWindow(
        "h1", window.window_start, window.window_end, window.event_count, window.features
    )
    with pytest.raises(ValueError, match="overlap or duplicate"):
        score_windows([window, duplicate], trained)


def test_normal_synthetic_scoring_same_support_range_is_not_anomalous():
    baseline = make_windows("h1", 200)
    trained = train_baselines(baseline, contamination=0.05)
    scoring = make_windows("h1", 5, base_ts=200 * 300)
    results = score_windows(scoring, trained)
    assert all(result.is_anomaly is False for result in results)


def test_moderate_new_spike_within_robust_range_is_not_anomalous():
    baseline = make_windows("h1", 200)
    trained = train_baselines(baseline, contamination=0.05)
    # login_failed median=3, MAD=1; six failures are a new ~2.02 robust-MAD
    # deviation, while the other features remain in the baseline's ordinary range.
    scoring = FeatureWindow(
        "h1",
        200 * 300,
        201 * 300,
        19,
        (19.0, 6.0, 5.0, 1.0, 1.0, 4.0, 2.0, 6.0 / 11.0),
    )
    result = score_windows([scoring], trained)[0]
    assert result.is_anomaly is False
    failed_deviation = next(
        item for item in result.feature_deviations
        if item.feature_name == "login_failed_count"
    )
    assert failed_deviation.robust_deviation == pytest.approx(2.024, abs=0.01)


def test_extreme_volume_and_diversity_case_is_anomalous():
    trained = train_baselines(make_windows("h1", 200))
    extreme = FeatureWindow(
        "h1",
        200 * 300,
        201 * 300,
        50,
        (50.0, 15.0, 2.0, 10.0, 3.0, 12.0, 5.0, 15 / 17),
    )
    result = score_windows([extreme], trained)[0]
    assert result.is_anomaly is True
    assert result.anomaly_score is not None and result.anomaly_score > 0


def test_maintenance_is_neutral_anomaly_language_and_medium_maximum():
    trained = train_baselines(make_windows("h1", 200))
    maintenance = FeatureWindow(
        "h1",
        200 * 300,
        201 * 300,
        10,
        (10.0, 0.0, 0.0, 8.0, 2.0, 3.0, 1.0, 0.0),
    )
    result = score_windows([maintenance], trained)[0]
    if result.is_anomaly:
        finding = to_findings([result])[0]
        assert finding.severity in {"low", "medium"}
        assert "Angriff" not in finding.description
        assert "bösartig" not in finding.description


def test_determinism_same_inputs_same_scores_and_decisions():
    baseline = make_windows("h1", 100)
    scoring = make_windows("h1", 2, base_ts=100 * 300)
    model_a = train_baselines(baseline, contamination=0.02)
    model_b = train_baselines(baseline, contamination=0.02)
    a = score_windows(scoring, model_a)
    b = score_windows(scoring, model_b)
    assert [
        (item.anomaly_score, item.is_anomaly) for item in a
    ] == [
        (item.anomaly_score, item.is_anomaly) for item in b
    ]


@pytest.mark.parametrize("contamination", [0.01, 0.02, 0.05, 0.5])
def test_valid_contamination_values_are_supported(contamination):
    trained = train_baselines(
        make_windows("h1", 100), contamination=contamination
    )
    assert trained.contamination == contamination


@pytest.mark.parametrize(
    "contamination",
    [True, False, 0, -0.1, 0.50001, float("nan"), float("inf"), "0.05"],
)
def test_invalid_contamination_values_are_rejected(contamination):
    with pytest.raises(ValueError):
        train_baselines(make_windows("h1", 30), contamination=contamination)


def test_empty_scoring_and_empty_baseline_are_safe():
    assert score_windows([], train_baselines([])) == []


def test_feature_window_validation_rejects_nonfinite_values():
    bad = FeatureWindow(
        "h1", 0, 300, 10,
        (10, 2, 3, 1, 0, 2, 1, float("nan")),
    )
    with pytest.raises(ValueError, match="finite"):
        train_baselines([bad] * 30)

@pytest.mark.parametrize(
    "features",
    [
        (1.0, 0.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0),
        (1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 0.0),
    ],
)
def test_distinct_counts_cannot_exceed_event_count(features):
    invalid = FeatureWindow("h1", 0, 300, 1, features)
    with pytest.raises(ValueError, match="cannot exceed event_count"):
        train_baselines([invalid] * 30)


def test_pre_epoch_timestamps_are_supported_with_negative_utc_windows():
    result = build_feature_windows(
        [make_event(ts="1969-12-31T23:59:59+00:00")]
    )
    assert len(result.windows) == 1
    assert result.windows[0].window_start == -300
    assert result.windows[0].window_end == 0

