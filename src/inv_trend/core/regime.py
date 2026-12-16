"""Market-state (regime) layer shared by eligibility checks and decision panels.

One pure classifier answers three questions the rest of the system needs:

* which state is the tape in (trend / weak trend / range / extreme risk),
* which side that state favours (long / short / none),
* how much of the trend-following risk budget it justifies.

Inputs are indicator values that upstream layers already computed (ADX/DMI,
ATR percentile, relative volume, short/long moving averages).  Nothing is
recomputed here, so the panel and the eligibility gate cannot drift apart.

The classifier is causal by construction: it only reads the last row plus the
closing prices up to and including that row.  No look-ahead window, no future
bar, no fitted parameter.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from .math_utils import finite_float

TREND_FRIENDLY = "TREND_FRIENDLY"
WEAK_TREND = "WEAK_TREND"
RANGE_BOUND = "RANGE_BOUND"
EXTREME_RISK = "EXTREME_RISK"
NEUTRAL = "NEUTRAL"

REGIMES = (TREND_FRIENDLY, WEAK_TREND, RANGE_BOUND, EXTREME_RISK, NEUTRAL)

# Blocking reason codes.  They match BlockedReason values in the eligibility
# adapter so a caller can map them without a translation table.
BLOCK_EXTREME_RISK = "MARKET_EXTREME_RISK"
BLOCK_RANGE_BOUND = "MARKET_RANGE_BOUND"
BLOCK_LIQUIDITY_DRY = "LIQUIDITY_DRY"
BLOCK_VOLATILITY_HIGH = "VOLATILITY_HIGH"
BLOCK_NO_DIRECTION = "NO_DIRECTION"
BLOCK_INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"


@dataclass(frozen=True)
class RegimeThresholds:
    """Thresholds for the state classifier.

    Defaults mirror MarketRegimeThresholds in the eligibility adapter so a
    deployment that overrides the YAML keeps a single set of numbers.
    """

    adx_weak: float = 20.0
    adx_strong: float = 30.0
    atr_low_percentile: float = 0.20
    atr_high_percentile: float = 0.80
    dry_relative_volume: float = 0.60
    efficiency_window: int = 20
    efficiency_weak: float = 0.30
    efficiency_strong: float = 0.55
    #: Bars a state change must hold before it becomes the confirmed state.
    #: 1 keeps the raw per-bar verdict (the historical behaviour).
    confirm_bars: int = 1


@dataclass(frozen=True)
class RegimeAssessment:
    """Explainable verdict for one symbol on one completed bar."""

    regime: str
    direction: str
    trend_strength: float
    volatility_state: str
    liquidity_state: str
    confidence: float
    position_scale: float
    applicable: bool
    evidence: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "regime": self.regime,
            "direction": self.direction,
            "trend_strength": round(self.trend_strength, 4),
            "volatility_state": self.volatility_state,
            "liquidity_state": self.liquidity_state,
            "confidence": round(self.confidence, 4),
            "position_scale": round(self.position_scale, 4),
            "applicable": self.applicable,
            "evidence": list(self.evidence),
            "blockers": list(self.blockers),
        }


def efficiency_ratio(closes: Sequence[float], window: int) -> float | None:
    """Kaufman efficiency ratio over the last window closes.

    abs(net move) / sum(abs(bar-to-bar moves)): 1.0 is a straight line, 0.0 is
    pure noise.  Requires window+1 finite closes; returns None otherwise
    instead of guessing from a truncated window.
    """

    if window < 2:
        raise ValueError("efficiency window must be >= 2")
    values = [float(value) for value in closes if _is_finite(value)]
    if len(values) < window + 1:
        return None
    window_values = values[-(window + 1):]
    net = abs(window_values[-1] - window_values[0])
    travelled = sum(
        abs(right - left) for left, right in zip(window_values, window_values[1:])
    )
    if travelled <= 0.0:
        return 0.0
    return min(1.0, net / travelled)


def assess_regime(
    *,
    close: float | None,
    ma_short: float | None = None,
    ma_long: float | None = None,
    adx: float | None = None,
    plus_di: float | None = None,
    minus_di: float | None = None,
    atr_percentile: float | None = None,
    relative_volume: float | None = None,
    closes: Sequence[float] | None = None,
    thresholds: RegimeThresholds | None = None,
) -> RegimeAssessment:
    """Classify one bar into a market state and an applicability verdict."""

    t = thresholds or RegimeThresholds()
    price = _number(close)
    if price is None or price <= 0.0:
        return _insufficient("close_missing")

    evidence: list[str] = []
    blockers: list[str] = []

    direction, direction_note = _direction(price, ma_short, ma_long, plus_di, minus_di)
    evidence.append(direction_note)

    structural = None
    if _number(ma_short) is not None and _number(ma_long) is not None:
        # Moving-average alignment is itself trend evidence: a slow 60/120
        # structure survives the noise that makes a 20-bar efficiency ratio
        # read near zero inside an intact uptrend.
        structural = 1.0 if direction != "none" else 0.0
    strength, strength_note = _trend_strength(
        adx=adx,
        efficiency=efficiency_ratio(closes or (), t.efficiency_window),
        structural=structural,
        thresholds=t,
    )
    evidence.append(strength_note)

    atr_pctile = _number(atr_percentile)
    volatility_state = _band(atr_pctile, t.atr_low_percentile, t.atr_high_percentile)
    volume = _number(relative_volume)
    liquidity_state = "unknown"
    if volume is not None:
        liquidity_state = "dry" if volume < t.dry_relative_volume else "normal"
    evidence.append("atr_percentile=" + _fmt(atr_pctile) + "->" + volatility_state)
    evidence.append("relative_volume=" + _fmt(volume) + "->" + liquidity_state)

    if strength is None:
        return _insufficient(*evidence)

    regime = _classify(strength, direction, volatility_state, t)
    if regime == EXTREME_RISK:
        blockers.append(BLOCK_EXTREME_RISK)
    elif regime == RANGE_BOUND:
        blockers.append(BLOCK_RANGE_BOUND)
    if direction == "none":
        blockers.append(BLOCK_NO_DIRECTION)
    if volatility_state == "high" and regime != EXTREME_RISK:
        blockers.append(BLOCK_VOLATILITY_HIGH)
    if liquidity_state == "dry":
        blockers.append(BLOCK_LIQUIDITY_DRY)

    confidence = _confidence(regime, strength, volatility_state, liquidity_state, t)
    scale = _position_scale(regime, liquidity_state)
    applicable = (
        regime in (TREND_FRIENDLY, WEAK_TREND)
        and direction != "none"
        and liquidity_state != "dry"
    )
    return RegimeAssessment(
        regime=regime,
        direction=direction,
        trend_strength=strength,
        volatility_state=volatility_state,
        liquidity_state=liquidity_state,
        confidence=confidence,
        position_scale=scale,
        applicable=applicable,
        evidence=tuple(evidence),
        blockers=tuple(blockers),
    )


def assess_regime_from_row(
    row: Mapping[str, Any],
    *,
    ma_short_period: int | None = None,
    ma_long_period: int | None = None,
    closes: Sequence[float] | None = None,
    thresholds: RegimeThresholds | None = None,
) -> RegimeAssessment:
    """Adapter for indicator rows (sma_<p> or sma_<p>_lag_0 columns)."""

    return assess_regime(
        close=_number(row.get("close")),
        ma_short=_sma(row, ma_short_period),
        ma_long=_sma(row, ma_long_period),
        adx=_number(row.get("adx")),
        plus_di=_number(row.get("plus_di")),
        minus_di=_number(row.get("minus_di")),
        atr_percentile=_number(row.get("atr_percentile")),
        relative_volume=_number(row.get("relative_volume")),
        closes=closes,
        thresholds=thresholds,
    )


def _sma(row: Mapping[str, Any], period: int | None) -> float | None:
    if period is None:
        return None
    for key in ("sma_" + str(period), "sma_" + str(period) + "_lag_0"):
        value = _number(row.get(key))
        if value is not None:
            return value
    return None


def _direction(
    close: float,
    ma_short: float | None,
    ma_long: float | None,
    plus_di: float | None,
    minus_di: float | None,
) -> tuple[str, str]:
    structural: str | None = None
    short, long = _number(ma_short), _number(ma_long)
    if short is not None and long is not None and short > 0.0 and long > 0.0:
        # Position against both averages, not the fast/slow cross: a recovery
        # that has reclaimed both lines is trend evidence even while the fast
        # average is still catching up with the slow one.
        if close > short and close > long:
            structural = "long"
        elif close < short and close < long:
            structural = "short"
        else:
            structural = "none"
    di_side: str | None = None
    pos, neg = _number(plus_di), _number(minus_di)
    if pos is not None and neg is not None and pos != neg:
        di_side = "long" if pos > neg else "short"
    if structural is None:
        return (di_side or "none"), "direction=" + (di_side or "none") + "(di_only)"
    if di_side is not None and di_side != structural and structural != "none":
        return "none", "direction=none(ma=" + structural + ",dmi=" + di_side + ")"
    return structural, "direction=" + structural + "(moving_average)"


def _trend_strength(
    *,
    adx: float | None,
    efficiency: float | None,
    structural: float | None,
    thresholds: RegimeThresholds,
) -> tuple[float | None, str]:
    parts: list[float] = []
    notes: list[str] = []
    if structural is not None:
        parts.append(structural)
        notes.append("structure=" + _fmt(structural))
    value = _number(adx)
    if value is not None:
        # Normalise ADX between a neutral 15 and a clearly trending 50.
        parts.append(_clamp((value - 15.0) / 35.0))
        notes.append("adx=" + _fmt(value))
    if efficiency is not None:
        parts.append(_clamp(efficiency))
        notes.append("efficiency=" + _fmt(efficiency))
    if not parts:
        return None, "trend_strength=unavailable"
    strength = sum(parts) / len(parts)
    return strength, "trend_strength=" + ",".join(notes) + "->" + _fmt(strength)


def _classify(
    strength: float, direction: str, volatility_state: str, t: RegimeThresholds
) -> str:
    # High volatility plus no directional edge is the one state that must hard
    # block: stops get hit by noise before a breakout can pay for the spread.
    if volatility_state == "high" and strength < t.efficiency_strong:
        return EXTREME_RISK
    if strength >= t.efficiency_strong and direction != "none":
        return TREND_FRIENDLY
    if strength >= t.efficiency_weak and direction != "none":
        return WEAK_TREND
    return RANGE_BOUND


def _confidence(
    regime: str,
    strength: float,
    volatility_state: str,
    liquidity_state: str,
    t: RegimeThresholds,
) -> float:
    if regime == TREND_FRIENDLY:
        margin = (strength - t.efficiency_strong) / max(1.0 - t.efficiency_strong, 1e-9)
    elif regime == WEAK_TREND:
        span = max(t.efficiency_strong - t.efficiency_weak, 1e-9)
        margin = (strength - t.efficiency_weak) / span
    elif regime == RANGE_BOUND:
        margin = (t.efficiency_weak - strength) / max(t.efficiency_weak, 1e-9)
    else:
        margin = 0.5 if volatility_state == "high" else 0.0
    coverage = sum(
        1.0 for known in (volatility_state != "unknown", liquidity_state != "unknown") if known
    ) / 2.0
    penalty = 0.0
    if volatility_state in ("high", "low"):
        penalty += 0.05
    if liquidity_state == "dry":
        penalty += 0.10
    # 0.9 is the ceiling: a rule-based state call should never claim certainty.
    return round(min(0.90, _clamp(0.35 + 0.45 * _clamp(margin) + 0.20 * coverage - penalty)), 4)


def _position_scale(regime: str, liquidity_state: str) -> float:
    """Fraction of the trend risk budget this state justifies.

    The ladder is monotone in applicability: a state where the breakout system
    is not applicable gets 0, not a token position.  Volatility is deliberately
    absent: the quantity formula already divides the risk budget by the ATR
    stop distance, so scaling again by ATR percentile would double-count it.
    Liquidity only ever scales down, never up.
    """

    base = {
        TREND_FRIENDLY: 1.0,
        WEAK_TREND: 0.8,
        NEUTRAL: 0.5,
        RANGE_BOUND: 0.0,
        EXTREME_RISK: 0.0,
    }.get(regime, 0.0)
    if liquidity_state == "dry":
        base *= 0.6
    return round(_clamp(base), 4)


def _insufficient(*evidence: str) -> RegimeAssessment:
    return RegimeAssessment(
        regime=NEUTRAL,
        direction="none",
        trend_strength=0.0,
        volatility_state="unknown",
        liquidity_state="unknown",
        confidence=0.0,
        position_scale=0.0,
        applicable=False,
        evidence=tuple(evidence) + (BLOCK_INSUFFICIENT_HISTORY,),
        blockers=(BLOCK_INSUFFICIENT_HISTORY,),
    )


def _band(value: float | None, low: float, high: float) -> str:
    if value is None:
        return "unknown"
    if value <= low:
        return "low"
    if value >= high:
        return "high"
    return "normal"


# ── 滞回与市场总开关 ────────────────────────────────────────────────────

def stabilize_states(raw_states: Sequence[str], *, confirm_bars: int) -> list[str]:
    """Stabilise a raw state series with an N-bar confirmation rule.

    A value of 1 or less returns the raw series unchanged, so the default path
    stays byte-identical to per-bar classification.  With N > 1 a state only
    becomes the confirmed state after N consecutive raw bars agree; leaving a
    state needs the same N-bar agreement, which removes one-day blips.
    """

    if confirm_bars <= 1:
        return list(raw_states)
    confirmed: list[str] = []
    current: str | None = None
    streak_state: str | None = None
    streak = 0
    for raw in raw_states:
        if raw == streak_state:
            streak += 1
        else:
            streak_state, streak = raw, 1
        if current is None:
            current = raw
        elif streak_state != current and streak >= confirm_bars:
            current = streak_state
        confirmed.append(current)
    return confirmed


def confirm_assessment(
    window: Sequence["RegimeAssessment"], *, confirm_bars: int
) -> "RegimeAssessment":
    """Return the last assessment with its state replaced by the confirmed one.

    The result keeps the evidence of the most recent bar that carried the
    confirmed state, then appends the raw/confirmed/streak triple so an auditor
    can see why the displayed state differs from today's raw read.
    """

    if not window:
        raise ValueError("window must contain at least one assessment")
    if confirm_bars <= 1:
        return window[-1]
    raws = [item.regime for item in window]
    confirmed = stabilize_states(raws, confirm_bars=confirm_bars)
    final = confirmed[-1]
    base = next((item for item in reversed(window) if item.regime == final), window[-1])
    streak = 0
    for raw in reversed(raws):
        if raw != final:
            break
        streak += 1
    return replace(
        base,
        evidence=base.evidence + (
            "raw_state=" + raws[-1],
            "confirmed_state=" + final,
            "confirmed_bars=" + str(streak),
        ),
    )


@dataclass(frozen=True)
class MarketThresholds:
    """Caps the market gate puts on a single symbol's position scale."""

    cap_trend: float = 1.0
    cap_weak: float = 0.8
    cap_range: float = 0.8
    cap_neutral: float = 0.5
    cap_extreme: float = 0.0
    breadth_guard_pct: float = 40.0
    required_indices: tuple[str, ...] = ("QQQ", "SPY")


@dataclass(frozen=True)
class _MarketAssessment:
    """Market-level gate: one state, one direction, one cap for the book."""

    regime: str
    direction: str
    allow_trend: bool
    cap_scale: float
    evidence: tuple[str, ...] = ()
    indices: tuple[str, ...] = ()
    degraded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "regime": self.regime,
            "direction": self.direction,
            "allow_trend": self.allow_trend,
            "cap_scale": round(self.cap_scale, 4),
            "evidence": list(self.evidence),
            "indices": list(self.indices),
            "degraded": self.degraded,
        }


_RANK = {EXTREME_RISK: 0, RANGE_BOUND: 1, NEUTRAL: 2, WEAK_TREND: 3, TREND_FRIENDLY: 4}


def assess_market_regime(
    states: Mapping[str, str],
    *,
    directions: Mapping[str, str] | None = None,
    breadth: Mapping[str, Any] | None = None,
    thresholds: MarketThresholds | None = None,
) -> _MarketAssessment:
    """Combine the index states into one gate.

    The weakest index wins (trend > weak > neutral > range > extreme): the gate
    may only downgrade what one symbol is allowed to do, never upgrade it.
    Breadth below the guard, or a degraded sample, caps a trend market at the
    weak-trend level instead of pretending the tape is broad.
    """

    t = thresholds or MarketThresholds()
    present = [name for name in t.required_indices if states.get(name) in _RANK]
    missing = [name for name in t.required_indices if name not in present]
    if missing:
        # A missing index must not silently halve the book: report the gate as
        # degraded and leave the cap at 1.0 so the data gap stays visible
        # instead of being laundered into a smaller position.
        return _MarketAssessment(
            regime=NEUTRAL,
            direction="none",
            allow_trend=True,
            cap_scale=t.cap_trend,
            evidence=("missing_index=" + ",".join(missing), "gate=degraded"),
            indices=tuple(present),
            degraded=True,
        )
    weakest = min((states[name] for name in present), key=lambda value: _RANK[value])
    direction_values = {(directions or {}).get(name, "none") for name in present}
    direction = direction_values.pop() if len(direction_values) == 1 else "none"
    cap = {
        TREND_FRIENDLY: t.cap_trend,
        WEAK_TREND: t.cap_weak,
        RANGE_BOUND: t.cap_range,
        NEUTRAL: t.cap_neutral,
        EXTREME_RISK: t.cap_extreme,
    }[weakest]
    evidence = [
        "indices=" + ",".join(name + ":" + states[name] for name in present),
        "weakest=" + weakest,
    ]
    above = (breadth or {}).get("above_ema55_pct")
    degraded = bool((breadth or {}).get("degraded"))
    if isinstance(above, (int, float)) and not isinstance(above, bool):
        if float(above) < t.breadth_guard_pct:
            cap = min(cap, t.cap_weak)
            evidence.append("breadth_guard=above_ema55_pct:" + format(float(above), ".1f"))
    if degraded:
        cap = min(cap, t.cap_weak)
        evidence.append("breadth_guard=degraded_sample")
    return _MarketAssessment(
        regime=weakest,
        direction=direction,
        allow_trend=cap >= t.cap_trend,
        cap_scale=cap,
        evidence=tuple(evidence),
        indices=tuple(present),
    )


def _number(value: Any) -> float | None:
    # 单一实现见 core.math_utils.finite_float；布尔值在此属类别错误，不等于 1.0。
    return finite_float(value, allow_bool=False)


def _is_finite(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and abs(number) != float("inf")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _fmt(value: float | None) -> str:
    return "na" if value is None else format(value, ".2f")