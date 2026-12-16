"""Indicator math shared by the data-source extension.

All functions are pure and return None for insufficient input; they never
invent a value.  Trend metrics consume OHLCV bars, value metrics consume a
fundamentals mapping, and portfolio metrics aggregate already-computed rows.
"""

from __future__ import annotations

import math
from statistics import pstdev
from typing import Any, Mapping, Sequence

TRADING_DAYS = 252


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _sma(closes: Sequence[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return _mean(list(closes[-period:]))


def _ema(closes: Sequence[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    seed = _mean(list(closes[:period]))
    assert seed is not None
    value = seed
    alpha = 2.0 / (period + 1.0)
    for price in closes[period:]:
        value = alpha * price + (1.0 - alpha) * value
    return value


def _pct_change(closes: Sequence[float], periods: int) -> float | None:
    if len(closes) <= periods:
        return None
    base = closes[-1 - periods]
    if base == 0:
        return None
    return (closes[-1] / base - 1.0) * 100.0


def _returns(closes: Sequence[float]) -> list[float]:
    result: list[float] = []
    for previous, current in zip(closes, closes[1:]):
        if previous > 0 and current > 0:
            result.append(math.log(current / previous))
    return result


def _volatility(closes: Sequence[float], period: int) -> float | None:
    if len(closes) <= period:
        return None
    sample = _returns(closes[-period - 1:])
    if len(sample) < 2:
        return None
    return pstdev(sample) * math.sqrt(TRADING_DAYS) * 100.0


def _atr(bars: Sequence[Mapping[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    true_ranges: list[float] = []
    for previous, current in zip(bars[-period - 1:-1], bars[-period:]):
        high = _finite(current.get("high"))
        low = _finite(current.get("low"))
        prev_close = _finite(previous.get("close"))
        if high is None or low is None or prev_close is None:
            continue
        true_ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return _mean(true_ranges) if true_ranges else None


def trend_metrics(bars: Sequence[Mapping[str, Any]], *, as_of: str | None = None) -> dict[str, Any]:
    """Compute trend/momentum/volatility/breakout metrics from OHLCV bars."""

    clean: list[dict[str, Any]] = []
    for bar in bars:
        close = _finite(bar.get("close"))
        if close is None or close <= 0:
            continue
        clean.append({
            "date": str(bar.get("date") or ""),
            "open": _finite(bar.get("open")),
            "high": _finite(bar.get("high")),
            "low": _finite(bar.get("low")),
            "close": close,
            "volume": _finite(bar.get("volume")),
        })
    clean.sort(key=lambda item: item["date"])
    if not clean:
        return {"as_of": as_of, "bar_count": 0, "warmup_ok": False,
                "missing": ["close"], "trend_score": None}

    closes = [bar["close"] for bar in clean]
    highs = [bar["high"] for bar in clean if bar["high"] is not None]
    lows = [bar["low"] for bar in clean if bar["low"] is not None]
    last = closes[-1]
    sma20 = _sma(closes, 20)
    sma50 = _sma(closes, 50)
    sma200 = _sma(closes, 200)
    ema20 = _ema(closes, 20)
    atr = _atr(clean, 14)
    high20 = max(highs[-21:-1]) if len(highs) >= 21 else None
    high55 = max(highs[-56:-1]) if len(highs) >= 56 else None
    low20 = min(lows[-21:-1]) if len(lows) >= 21 else None
    low55 = min(lows[-56:-1]) if len(lows) >= 56 else None
    peak = max(closes[-TRADING_DAYS:]) if closes else None

    checks = [
        (last > sma20) if sma20 is not None else None,
        (sma20 > sma50) if sma20 is not None and sma50 is not None else None,
        (sma50 > sma200) if sma50 is not None and sma200 is not None else None,
        (_pct_change(closes, 20) or 0) > 0 if len(closes) > 20 else None,
        (_pct_change(closes, 60) or 0) > 0 if len(closes) > 60 else None,
        (last >= peak * 0.75) if peak else None,
    ]
    valid = [item for item in checks if item is not None]
    trend_score = round(100.0 * sum(1 for item in valid if item) / len(valid), 2) if valid else None

    missing: list[str] = []
    for name, value in (("sma_20", sma20), ("sma_50", sma50), ("sma_200", sma200), ("atr_14", atr)):
        if value is None:
            missing.append(name)
    return {
        "as_of": as_of or clean[-1]["date"] or None,
        "bar_count": len(clean),
        "first_bar": clean[0]["date"] or None,
        "last_bar": clean[-1]["date"] or None,
        "close": last,
        "sma_20": sma20,
        "sma_50": sma50,
        "sma_200": sma200,
        "ema_20": ema20,
        "momentum_20_pct": _pct_change(closes, 20),
        "momentum_60_pct": _pct_change(closes, 60),
        "momentum_120_pct": _pct_change(closes, 120),
        "volatility_20_pct": _volatility(closes, 20),
        "volatility_60_pct": _volatility(closes, 60),
        "atr_14": atr,
        "atr_pct": (atr / last * 100.0) if atr is not None and last else None,
        "high_20": high20,
        "high_55": high55,
        "low_20": low20,
        "low_55": low55,
        "breakout_20": bool(high20 is not None and last > high20),
        "breakout_55": bool(high55 is not None and last > high55),
        "breakdown_20": bool(low20 is not None and last < low20),
        "drawdown_from_252d_high_pct": ((last / peak - 1.0) * 100.0) if peak else None,
        "above_sma_20": None if sma20 is None else last > sma20,
        "above_sma_50": None if sma50 is None else last > sma50,
        "above_sma_200": None if sma200 is None else last > sma200,
        "trend_score": trend_score,
        "warmup_ok": bool(sma200 is not None and len(clean) >= 200),
        "missing": missing,
    }


def value_metrics(
    fundamentals: Mapping[str, Any] | None,
    *,
    price: float | None = None,
    discount_rate: float = 0.10,
    growth_rate: float = 0.03,
) -> dict[str, Any]:
    """Value metrics with explicit missing-data reasons (no fabricated inputs)."""

    unavailable = {
        "status": "unavailable",
        "valuation": None,
        "earnings_yield_pct": None,
        "fcf_yield_pct": None,
        "dividend_yield_pct": None,
        "margin_of_safety_pct": None,
        "intrinsic_value": None,
        "missing": ["fundamentals"],
        "reason": "未接入基本面数据源（EPS/FCF/股息/净资产），不计算估值与安全边际",
    }
    if not fundamentals:
        return unavailable

    data = dict(fundamentals)
    current_price = _finite(price if price is not None else data.get("price"))
    eps = _finite(data.get("eps"))
    pe = _finite(data.get("pe"))
    fcf_ps = _finite(data.get("fcf_per_share"))
    dividend_ps = _finite(data.get("dividend_per_share"))
    book_ps = _finite(data.get("book_value_per_share"))
    missing: list[str] = []
    if current_price is None or current_price <= 0:
        missing.append("price")
    if eps is not None and current_price and eps > 0:
        pe = current_price / eps
    elif pe is None and eps is not None and current_price:
        pe = None
    if pe is not None and pe <= 0:
        pe = None
    earnings_yield = (100.0 / pe) if pe else None
    fcf_yield = (fcf_ps / current_price * 100.0) if fcf_ps is not None and current_price else None
    dividend_yield = (dividend_ps / current_price * 100.0) if dividend_ps is not None and current_price else None
    intrinsic = None
    margin = None
    if fcf_ps is not None and discount_rate > growth_rate:
        intrinsic = fcf_ps * (1.0 + growth_rate) / (discount_rate - growth_rate)
        if current_price and intrinsic > 0:
            margin = (1.0 - current_price / intrinsic) * 100.0
    if eps is None and pe is None:
        missing.append("eps/pe")
    if fcf_ps is None:
        missing.append("fcf_per_share")
    if dividend_ps is None:
        missing.append("dividend_per_share")
    if book_ps is None:
        missing.append("book_value_per_share")
    pb = (current_price / book_ps) if current_price and book_ps else None
    valuation = {
        "pe": pe, "pb": pb,
        "earnings_yield_pct": earnings_yield,
        "fcf_yield_pct": fcf_yield,
        "dividend_yield_pct": dividend_yield,
    }
    status = "complete" if not missing else "partial"
    return {
        "status": status,
        "valuation": valuation,
        "earnings_yield_pct": earnings_yield,
        "fcf_yield_pct": fcf_yield,
        "dividend_yield_pct": dividend_yield,
        "margin_of_safety_pct": margin,
        "intrinsic_value": intrinsic,
        "assumptions": {"discount_rate": discount_rate, "growth_rate": growth_rate},
        "missing": missing,
        "reason": "按 owner earnings 永续增长模型估算；缺项不补零" if not missing else "部分基本面字段缺失，已逐项登记",
    }


def portfolio_metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Portfolio-level aggregation over rows carrying weight/trend fields."""

    usable = [row for row in rows if row]
    if not usable:
        return {"count": 0, "gross_exposure": 0.0, "hhi": None, "effective_n": None,
                "breadth_above_sma_200_pct": None, "weighted_momentum_60_pct": None,
                "weighted_volatility_20_pct": None, "average_trend_score": None}
    weights: list[float] = []
    for row in usable:
        weight = _finite(row.get("weight"))
        weights.append(abs(weight) if weight is not None else 1.0)
    total = sum(weights) or 1.0
    normalized = [weight / total for weight in weights]

    def weighted(field: str) -> float | None:
        pairs = [(_finite(row.get(field)), weight) for row, weight in zip(usable, normalized)]
        pairs = [(value, weight) for value, weight in pairs if value is not None]
        if not pairs:
            return None
        denominator = sum(weight for _, weight in pairs)
        return sum(value * weight for value, weight in pairs) / denominator if denominator else None

    above = [row.get("above_sma_200") for row in usable if row.get("above_sma_200") is not None]
    hhi = sum(weight * weight for weight in normalized)
    return {
        "count": len(usable),
        "gross_exposure": sum(weights),
        "hhi": hhi,
        "effective_n": (1.0 / hhi) if hhi else None,
        "top_weight": max(normalized),
        "breadth_above_sma_200_pct": (100.0 * sum(1 for item in above if item) / len(above)) if above else None,
        "weighted_momentum_60_pct": weighted("momentum_60_pct"),
        "weighted_volatility_20_pct": weighted("volatility_20_pct"),
        "average_trend_score": weighted("trend_score"),
    }


def valuation_block(
    fundamentals: Mapping[str, Any] | None,
    *,
    price: float | None = None,
    generated_at: Any = None,
    now: Any = None,
    max_age_hours: float = 168.0,
) -> dict[str, Any]:
    """Value metrics plus freshness, so a stale artifact can never look usable."""

    from .freshness import freshness_report

    metrics = value_metrics(fundamentals, price=price)
    if generated_at is None and isinstance(fundamentals, Mapping):
        generated_at = fundamentals.get("generated_at_utc") or fundamentals.get("generated_at")
    report = freshness_report(generated_at, now=now, max_age_hours=max_age_hours,
                              label="fundamentals")
    usable = bool(report["fresh"]) and metrics.get("status") in {"complete", "partial"}
    reason = metrics.get("reason")
    if not report["fresh"]:
        prefix = f"{reason}；基本面产物时效未通过：{report['reason']}" if reason else report["reason"]
        reason = prefix
    return {**metrics, "usable": usable, "freshness": report, "reason": reason}
