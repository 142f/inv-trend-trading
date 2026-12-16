"""Derive one symbol's decision-panel payload from completed D1 bars.

All rating / family-vote / volatility logic is delegated to
:mod:`inv_trend.core.strategy.daily.strategy_checks` so the panel shares the
daily chain's single scoring source.  This module only adds the panel
specific derivations that the daily chain does not emit: breakout distance,
stop levels, exit channels and the risk-budgeted share count.
"""

from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from inv_trend.adapters.multi_asset.strategy.sizing import risk_sized_qty
from inv_trend.data.indicators import valuation_block
from inv_trend.config.thresholds import DEFAULT as _THRESHOLDS
from inv_trend.core.regime import (
    RegimeThresholds,
    assess_regime_from_row,
    confirm_assessment,
)
from inv_trend.core.strategy.daily.strategy_checks import (
    analyze_prepared_strategy_checks,
    prepare_daily_strategy_checks,
    turtle_entry_periods,
)

def derive_symbol_decision(
    bars: pd.DataFrame,
    prepared: pd.DataFrame,
    config,
    *,
    session_anchor: pd.Timestamp | str,
    equity: float,
    risk_pct: float,
    stop_n: float,
    fundamentals: Mapping[str, Any] | None = None,
    fundamentals_generated_at: Any = None,
) -> dict[str, Any]:
    """Return the decision block for the latest completed bar.

    ``bars`` is the timestamp-indexed OHLCV frame, ``prepared`` the feature
    frame built from the same bars with a feature request whose donchian
    periods cover ``turtle_entry_periods(config)`` plus the exit period 10
    (the snapshot script's ``REQUEST`` guarantees both).
    """

    checks = prepare_daily_strategy_checks(
        bars, config, session_anchor=session_anchor, prepared_base=prepared,
    )
    state = analyze_prepared_strategy_checks(checks)
    regime = _regime(checks, config)
    rating = state["rating"]
    volatility = state["volatility"]
    volume = state["volume"]
    trend = state["trend_quality"]

    row = prepared.iloc[-1]
    close = _optional(row.get("close"))
    atr = _optional(row.get("atr"))
    stops = _stops(close, atr, stop_n)
    targets = _targets(row, close)
    return {
        "family_votes": dict(rating.get("family_votes") or {}),
        "rating": {
            "grade": rating.get("grade"),
            "direction": rating.get("direction"),
            "score": _round(rating.get("score")),
            "aligned_families": list(rating.get("aligned_families") or []),
            "quality_adjustments": list(rating.get("quality_adjustments") or []),
        },
        "volatility": {
            "state": volatility.get("state"),
            "percentile": _round(volatility.get("percentile")),
        },
        "trend_quality": {
            "adx": _round(trend.get("adx")),
            "confirmed": bool(trend.get("confirmed")),
        },
        "volume": {
            "relative_volume": _round(volume.get("relative_volume")),
            "confirmed": bool(volume.get("confirmed")),
        },
        "breakouts": _breakouts(row, config),
        "stops": stops,
        "targets": targets,
        "risk_reward": _risk_reward(close, stops, targets),
        "exits": _exits(row),
        "regime": regime.to_dict(),
        "valuation": valuation_block(fundamentals, price=close,
                                     generated_at=fundamentals_generated_at),
        "sizing": _sizing(equity, risk_pct, stop_n, atr, regime),
        "suggested_qty": _sized_qty(equity, risk_pct, stop_n, atr, regime),
    }


#: Consecutive completed bars a state change must hold before the desk uses it.
#: One bar is the raw classifier.  Three bars cut daily state flips by 53.6% on
#: the 60-symbol / 27,992-bar check (scripts/状态滞回评估_v1.py) at the cost of a
#: three-session lag on genuine regime changes; a weekly-to-monthly holding
#: period tolerates that lag.
REGIME_CONFIRM_BARS = _THRESHOLDS.regime_confirm_bars


def _regime(checks, config):
    """Classify the completed D1 tape with the shared, confirmed state layer.

    The longest two configured averages carry the structural test; each bar in
    the confirmation window is classified with the closes available up to that
    bar, so no future close can enter the verdict.
    """

    periods = sorted(int(period) for period in getattr(config, "sma_periods", ()) or ())
    window = int(getattr(config, "atr_percentile_lookback", 20) or 20)
    base = checks.base
    thresholds = RegimeThresholds(
        adx_weak=float(getattr(config, "adx_threshold", 20.0)),
        adx_strong=float(getattr(config, "adx_threshold", 20.0)) + _THRESHOLDS.regime_adx_strong_offset,
        atr_low_percentile=float(getattr(config, "atr_normal_percentile_low", 0.2)),
        atr_high_percentile=float(getattr(config, "atr_normal_percentile_high", 0.8)),
        efficiency_window=_THRESHOLDS.efficiency_window,
        confirm_bars=REGIME_CONFIRM_BARS,
    )
    position = len(base) - 1
    start = max(0, position - REGIME_CONFIRM_BARS + 1)
    window_assessments = [
        assess_regime_from_row(
            base.iloc[index],
            ma_short_period=periods[-2] if len(periods) >= 2 else None,
            ma_long_period=periods[-1] if len(periods) >= 2 else None,
            closes=list(base["close"].iloc[max(0, index - window): index + 1]),
            thresholds=thresholds,
        )
        for index in range(start, position + 1)
    ]
    return confirm_assessment(window_assessments, confirm_bars=REGIME_CONFIRM_BARS)


def _side_scales(regime) -> dict:
    """Per-side scale: never take a counter-trend entry in the state's tape.

    Long and short are not symmetric in an equity book: the short leg pays
    borrow, has no uptick exemption and is the first to be cut when the tape is
    rising.  The state's own direction therefore zeroes the opposite side
    instead of only shrinking it.
    """

    scale = float(getattr(regime, "position_scale", 0.0))
    direction = getattr(regime, "direction", "none")
    return {
        "long": scale if direction == "long" else 0.0,
        "short": scale if direction == "short" else 0.0,
    }


def _sized_qty(equity: float, risk_pct: float, stop_n: float, atr, regime) -> dict:
    """Risk-budgeted share count after the state scale is applied per side."""

    base = _qty(equity, risk_pct, stop_n, atr)
    return {
        side: (int(base * scale) if scale > 0.0 else 0)
        for side, scale in _side_scales(regime).items()
    }


def _sizing(equity: float, risk_pct: float, stop_n: float, atr, regime) -> dict:
    """Audit trail for the share count: budget, state scale and both quantities."""

    base = _qty(equity, risk_pct, stop_n, atr)
    scales = _side_scales(regime)
    return {
        "state_scale": round(float(getattr(regime, "position_scale", 0.0)), 4),
        "side_scale": {side: round(value, 4) for side, value in scales.items()},
        "risk_pct_effective": round(float(risk_pct) * scales.get("long", 0.0), 6),
        "base_qty": {"long": base, "short": base},
        "adjusted_qty": _sized_qty(equity, risk_pct, stop_n, atr, regime),
    }


def _breakouts(row: pd.Series, config) -> list[dict[str, Any]]:
    """Entry trigger per turtle entry period and direction.

    ``distance_pct`` is positive while the trigger has not been reached and
    negative once the close is beyond it; the comparison operators match
    ``_turtle_direction`` exactly (strict ``>`` / ``<``).
    """

    close = _optional(row.get("close"))
    entries: list[dict[str, Any]] = []
    for period in turtle_entry_periods(config):
        for direction, level_key in (("long", f"channel_high_{period}"), ("short", f"channel_low_{period}")):
            level = _optional(row.get(level_key))
            if close is None or level is None:
                entries.append({"period": period, "direction": direction, "level": None,
                                "distance_pct": None, "triggered": False})
                continue
            if direction == "long":
                distance = (level - close) / close * 100.0
                triggered = close > level
            else:
                distance = (close - level) / close * 100.0
                triggered = close < level
            entries.append({
                "period": period,
                "direction": direction,
                "level": _round(level),
                "distance_pct": _round(distance, 2),
                "triggered": bool(triggered),
            })
    return entries


def _stops(close: float | None, atr: float | None, stop_n: float) -> dict[str, float | None]:
    if close is None or atr is None:
        return {"long": None, "short": None}
    return {
        "long": _round(close - stop_n * atr),
        "short": _round(close + stop_n * atr),
    }


def _targets(row: pd.Series, close: float | None) -> dict[str, float | None]:
    """Nearest structural target per direction from the 20/55-day channel edges.

    Long picks the lowest channel high above the close, short the highest channel
    low below it.  ``None`` when no level sits on that side (for example a fresh
    breakout with no overhead structure), so a card never shows a fake objective.
    """

    highs = [v for v in (_optional(row.get("channel_high_20")),
                         _optional(row.get("channel_high_55"))) if v is not None]
    lows = [v for v in (_optional(row.get("channel_low_20")),
                        _optional(row.get("channel_low_55"))) if v is not None]
    above = min((h for h in highs if close is not None and h > close), default=None)
    below = max((v for v in lows if close is not None and v < close), default=None)
    return {"long": _round(above) if above is not None else None,
            "short": _round(below) if below is not None else None}


def _risk_reward(close: float | None, stops: dict, targets: dict) -> dict[str, float | None]:
    """R multiple from the current close to that structural target per unit of 1N risk.

    ``risk`` is ``close - stop`` (long) or ``stop - close`` (short); the multiple
    stays ``None`` when the stop or the target sits on the wrong side of the close,
    so a stale or inverted level never renders as a fake ratio.
    """

    out: dict[str, float | None] = {"long": None, "short": None}
    if close is None:
        return out
    for direction in ("long", "short"):
        stop = stops.get(direction)
        target = targets.get(direction)
        if stop is None or target is None:
            continue
        risk = close - stop if direction == "long" else stop - close
        reward = target - close if direction == "long" else close - target
        if risk <= 0 or reward <= 0:
            continue
        out[direction] = _round(reward / risk, 2)
    return out


def _exits(row: pd.Series) -> dict[str, float | None]:
    return {
        "long_fast": _round(row.get("channel_low_10")),
        "long_slow": _round(row.get("channel_low_20")),
        "short_fast": _round(row.get("channel_high_10")),
        "short_slow": _round(row.get("channel_high_20")),
    }


def _qty(equity: float, risk_pct: float, stop_n: float, atr: float | None) -> int:
    if atr is None:
        return 0
    return int(risk_sized_qty(float(equity), float(risk_pct), stop_n * atr, 1.0, 1.0))


def _optional(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _round(value, digits: int = 4):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)
