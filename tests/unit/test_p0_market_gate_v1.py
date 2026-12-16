"""Contracts for regime hysteresis and the market-level gate."""

from __future__ import annotations

import pytest
from inv_trend.core.regime import (
    EXTREME_RISK,
    NEUTRAL,
    RANGE_BOUND,
    TREND_FRIENDLY,
    WEAK_TREND,
    MarketThresholds,
    assess_market_regime,
    assess_regime,
    confirm_assessment,
    stabilize_states,
)


def _verdict(close: float, ma_short: float, ma_long: float, adx: float, percentile: float = 0.5):
    return assess_regime(
        close=close, ma_short=ma_short, ma_long=ma_long, adx=adx,
        atr_percentile=percentile, relative_volume=1.0, closes=[close] * 40,
    )


def test_confirm_bars_one_is_byte_identical_to_the_raw_state() -> None:
    raws = [TREND_FRIENDLY, TREND_FRIENDLY, RANGE_BOUND, TREND_FRIENDLY, EXTREME_RISK]
    assert stabilize_states(raws, confirm_bars=1) == raws


def test_one_bar_blip_does_not_switch_the_confirmed_state() -> None:
    raws = [TREND_FRIENDLY, TREND_FRIENDLY, RANGE_BOUND, TREND_FRIENDLY, TREND_FRIENDLY]
    assert stabilize_states(raws, confirm_bars=3)[-1] == TREND_FRIENDLY


def test_three_consecutive_bars_do_switch_and_reduce_switches() -> None:
    raws = [TREND_FRIENDLY, RANGE_BOUND, TREND_FRIENDLY, RANGE_BOUND, RANGE_BOUND,
            RANGE_BOUND, TREND_FRIENDLY, TREND_FRIENDLY, TREND_FRIENDLY]
    confirmed = stabilize_states(raws, confirm_bars=3)
    assert confirmed[-1] == TREND_FRIENDLY
    raw_switches = sum(1 for left, right in zip(raws, raws[1:]) if left != right)
    confirmed_switches = sum(
        1 for left, right in zip(confirmed, confirmed[1:]) if left != right
    )
    assert confirmed_switches * 2 <= raw_switches


def test_confirm_assessment_keeps_the_last_verdict_and_adds_audit_evidence() -> None:
    window = [
        _verdict(101.0, 100.0, 99.0, 40.0),
        _verdict(99.0, 100.0, 101.0, 10.0),
        _verdict(101.0, 100.0, 99.0, 40.0),
    ]
    confirmed = confirm_assessment(window, confirm_bars=3)
    assert confirmed.regime == TREND_FRIENDLY
    joined = " ".join(confirmed.evidence)
    assert "raw_state=" in joined and "confirmed_state=" in joined and "confirmed_bars=" in joined


def test_hysteresis_lowers_state_flips_on_a_threshold_tape() -> None:
    up = _verdict(101.0, 100.0, 99.0, 40.0)
    down = assess_regime(
        close=99.0, ma_short=100.0, ma_long=101.0, adx=10.0,
        atr_percentile=0.5, relative_volume=1.0, closes=[99.0] * 40,
    )
    assert up.regime == TREND_FRIENDLY and down.regime == WEAK_TREND
    raws = [up.regime if index % 2 == 0 else down.regime for index in range(30)]
    confirmed = stabilize_states(raws, confirm_bars=3)
    raw_switches = sum(1 for left, right in zip(raws, raws[1:]) if left != right)
    confirmed_switches = sum(
        1 for left, right in zip(confirmed, confirmed[1:]) if left != right
    )
    assert confirmed_switches < raw_switches
    assert confirmed_switches * 2 <= raw_switches


@pytest.mark.parametrize(
    "left,right,expected_regime,expected_cap",
    [
        (TREND_FRIENDLY, TREND_FRIENDLY, TREND_FRIENDLY, 1.0),
        (TREND_FRIENDLY, WEAK_TREND, WEAK_TREND, 0.8),
        (RANGE_BOUND, RANGE_BOUND, RANGE_BOUND, 0.8),
        (EXTREME_RISK, TREND_FRIENDLY, EXTREME_RISK, 0.0),
        (NEUTRAL, TREND_FRIENDLY, NEUTRAL, 0.5),
    ],
)
def test_market_gate_table(left, right, expected_regime, expected_cap) -> None:
    gate = assess_market_regime(
        {"QQQ": left, "SPY": right},
        directions={"QQQ": "long", "SPY": "long"},
        breadth={"above_ema55_pct": 60.0, "degraded": False},
    )
    assert gate.regime == expected_regime
    assert gate.cap_scale == pytest.approx(expected_cap)
    assert gate.allow_trend is (expected_cap >= 1.0)


def test_market_gate_breadth_guard_caps_a_trend_market() -> None:
    gate = assess_market_regime(
        {"QQQ": TREND_FRIENDLY, "SPY": TREND_FRIENDLY},
        directions={"QQQ": "long", "SPY": "long"},
        breadth={"above_ema55_pct": 30.0, "degraded": False},
    )
    assert gate.regime == TREND_FRIENDLY
    assert gate.cap_scale == pytest.approx(0.8)
    assert any("breadth" in item for item in gate.evidence)


def test_market_gate_degrades_without_scaling_when_an_index_is_missing() -> None:
    gate = assess_market_regime({"QQQ": TREND_FRIENDLY}, directions={}, breadth={})
    assert gate.regime == NEUTRAL
    assert gate.degraded is True
    assert gate.cap_scale == 1.0
    assert any("missing_index" in item for item in gate.evidence)
    assert any(item == "gate=degraded" for item in gate.evidence)


def test_market_thresholds_are_configurable() -> None:
    custom = MarketThresholds(cap_weak=0.6, cap_neutral=0.4)
    gate = assess_market_regime(
        {"QQQ": WEAK_TREND, "SPY": WEAK_TREND}, directions={}, breadth={}, thresholds=custom,
    )
    assert gate.cap_scale == pytest.approx(0.6)
