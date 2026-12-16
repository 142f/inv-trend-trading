"""Contract tests for the shared market-state classifier."""

from __future__ import annotations

import json

import pytest
from inv_trend.core.regime import (
    BLOCK_EXTREME_RISK,
    BLOCK_LIQUIDITY_DRY,
    BLOCK_NO_DIRECTION,
    BLOCK_RANGE_BOUND,
    EXTREME_RISK,
    NEUTRAL,
    RANGE_BOUND,
    TREND_FRIENDLY,
    WEAK_TREND,
    RegimeThresholds,
    assess_regime,
    assess_regime_from_row,
    efficiency_ratio,
)


def _ramp(start: float, end: float, steps: int) -> list[float]:
    return [start + (end - start) * index / (steps - 1) for index in range(steps)]


def test_trend_friendly_requires_structure_and_direction() -> None:
    closes = _ramp(80.0, 120.0, 60)
    verdict = assess_regime(
        close=closes[-1], ma_short=115.0, ma_long=105.0, adx=32.0,
        plus_di=30.0, minus_di=12.0, atr_percentile=0.5, relative_volume=1.1,
        closes=closes,
    )
    assert verdict.regime == TREND_FRIENDLY
    assert verdict.direction == "long"
    assert verdict.applicable is True
    assert verdict.position_scale == 1.0
    assert verdict.confidence > 0.6


def test_flat_tape_is_range_bound_and_gets_no_position() -> None:
    closes = [100.0] * 40
    verdict = assess_regime(
        close=100.0, ma_short=100.0, ma_long=100.0, adx=5.0,
        atr_percentile=0.5, relative_volume=1.0, closes=closes,
    )
    assert verdict.regime == RANGE_BOUND
    assert verdict.direction == "none"
    assert verdict.applicable is False
    assert verdict.position_scale == 0.0
    assert BLOCK_RANGE_BOUND in verdict.blockers


def test_high_volatility_without_edge_is_extreme_risk() -> None:
    verdict = assess_regime(
        close=100.0, adx=12.0, atr_percentile=0.95, relative_volume=1.0,
        closes=[100.0, 103.0, 98.0, 102.0, 97.0, 101.0],
    )
    assert verdict.regime == EXTREME_RISK
    assert verdict.position_scale == 0.0
    assert BLOCK_EXTREME_RISK in verdict.blockers


def test_dry_liquidity_scales_the_budget_and_raises_a_blocker() -> None:
    closes = _ramp(80.0, 120.0, 60)
    verdict = assess_regime(
        close=120.0, ma_short=115.0, ma_long=105.0, adx=32.0,
        atr_percentile=0.5, relative_volume=0.2, closes=closes,
    )
    assert verdict.liquidity_state == "dry"
    assert BLOCK_LIQUIDITY_DRY in verdict.blockers
    assert verdict.applicable is False
    assert verdict.position_scale == pytest.approx(0.6)


def test_conflicting_structure_and_dmi_yields_no_direction() -> None:
    verdict = assess_regime(
        close=120.0, ma_short=115.0, ma_long=105.0, adx=32.0,
        plus_di=10.0, minus_di=30.0, atr_percentile=0.5, relative_volume=1.0,
        closes=_ramp(80.0, 120.0, 60),
    )
    assert verdict.direction == "none"
    assert BLOCK_NO_DIRECTION in verdict.blockers
    assert verdict.applicable is False


def test_insufficient_history_is_neutral_never_guessed() -> None:
    verdict = assess_regime(close=100.0, closes=[100.0, 101.0])
    assert verdict.regime == NEUTRAL
    assert verdict.position_scale == 0.0
    assert verdict.confidence == 0.0


def test_efficiency_ratio_reads_only_the_requested_window() -> None:
    window = 20
    tail = _ramp(100.0, 120.0, window + 1)
    noisy_prefix = [50.0, 130.0, 60.0, 140.0] * 5
    assert efficiency_ratio(noisy_prefix + tail, window) == pytest.approx(
        efficiency_ratio(tail, window)
    )
    assert efficiency_ratio(tail[: window], window) is None


def test_row_adapter_accepts_both_sma_column_names() -> None:
    common = {
        "close": 120.0, "adx": 32.0, "plus_di": 30.0, "minus_di": 12.0,
        "atr_percentile": 0.5, "relative_volume": 1.0,
    }
    lagged = assess_regime_from_row(
        {**common, "sma_55_lag_0": 115.0, "sma_120_lag_0": 105.0},
        ma_short_period=55, ma_long_period=120,
        closes=_ramp(80.0, 120.0, 60),
    )
    plain = assess_regime_from_row(
        {**common, "sma_55": 115.0, "sma_120": 105.0},
        ma_short_period=55, ma_long_period=120,
        closes=_ramp(80.0, 120.0, 60),
    )
    assert lagged.direction == plain.direction == "long"
    assert lagged.regime == plain.regime == TREND_FRIENDLY


def test_assessment_serialises_for_the_panel_payload() -> None:
    verdict = assess_regime(
        close=100.0, adx=25.0, atr_percentile=0.5, relative_volume=1.0,
        closes=_ramp(90.0, 100.0, 60),
    )
    payload = verdict.to_dict()
    assert json.loads(json.dumps(payload))["regime"] == verdict.regime
    assert payload["position_scale"] == verdict.position_scale


def test_thresholds_are_overridable_for_other_markets() -> None:
    strict = RegimeThresholds(efficiency_weak=0.9, efficiency_strong=0.95)
    verdict = assess_regime(
        close=100.0, adx=20.0, closes=_ramp(90.0, 100.0, 60), thresholds=strict,
    )
    assert verdict.regime in (RANGE_BOUND, WEAK_TREND)
    assert verdict.regime != TREND_FRIENDLY
