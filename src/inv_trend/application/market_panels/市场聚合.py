"""Market-level aggregation and the temperature history for the panels."""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from inv_trend.config.thresholds import DEFAULT as _THRESHOLDS

HISTORY_SCHEMA_VERSION = 1
# 口径参数单一真源见 config/thresholds.py 与 config/market_thresholds.yaml；
# 这里的模块级别名保持不变，避免既有导入方与测试改签名。
NEAR_TRIGGER_PCT = _THRESHOLDS.near_trigger_pct
ADX_STRONG = _THRESHOLDS.adx_strong
# Below this share of usable rows the breadth block is reported as degraded:
# a ratio computed on a thin sample is not comparable with a full one.
DEGRADED_MIN_VALID_RATIO = _THRESHOLDS.degraded_min_valid_ratio
_TEMPERATURE_WEIGHTS = _THRESHOLDS.temperature_weights


def aggregate_market(rows: list[dict], *, as_of: str, generated_at: str, data_health: dict) -> dict:
    """Aggregate per-symbol decision rows into the market block.

    Every breadth ratio uses its own valid sample as the denominator.  Using
    len(rows) (the earlier behaviour) mixed "no data" with "below the average"
    and understated breadth exactly on the days with missing rows.
    """

    ratings: dict[str, int] = {}
    breakout_counts = {"long_20": 0, "long_55": 0, "short_20": 0, "short_55": 0}
    volatility_counts = {"low": 0, "normal": 0, "high": 0, "unavailable": 0}
    macd_long = 0
    above_sma20 = above_ema55 = adx_strong = 0
    macd_valid = sma20_valid = ema55_valid = adx_valid = 0
    counted = 0
    adx_values: list[float] = []
    rel_volumes: list[float] = []
    triggered = 0
    triggered_ab = 0
    near = 0
    regime_counts: dict[str, int] = {}
    confidence_total = 0.0
    confidence_rows = 0
    applicable = 0
    for row in rows:
        decision = row.get("decision") or {}
        regime = decision.get("regime") or {}
        regime_name = regime.get("regime")
        if isinstance(regime_name, str) and regime_name:
            regime_counts[regime_name] = regime_counts.get(regime_name, 0) + 1
            confidence = regime.get("confidence")
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
                confidence_total += float(confidence)
                confidence_rows += 1
            if regime.get("applicable") is True:
                applicable += 1
        rating = decision.get("rating") or {}
        grade = rating.get("grade") or "NONE"
        direction = rating.get("direction")
        if grade in ("CONFLICT", "NONE"):
            key = grade
        else:
            key = f"{grade}_{'long' if direction == 'long' else 'short'}"
        ratings[key] = ratings.get(key, 0) + 1
        entries = decision.get("breakouts") or []
        for item in entries:
            if item.get("triggered"):
                breakout_counts[f"{item['direction']}_{item['period']}"] = (
                    breakout_counts.get(f"{item['direction']}_{item['period']}", 0) + 1
                )
        symbol_triggered = any(item.get("triggered") for item in entries)
        symbol_near = any(
            not item.get("triggered")
            and item.get("distance_pct") is not None
            and 0 < item["distance_pct"] <= NEAR_TRIGGER_PCT
            for item in entries
        )
        strong_triggered = (
            symbol_triggered and grade in ("A", "B") and direction in ("long", "short")
        )
        if symbol_triggered:
            triggered += 1
            if strong_triggered:
                triggered_ab += 1
        elif symbol_near:
            near += 1
        state = (decision.get("volatility") or {}).get("state")
        volatility_counts[state if state in ("low", "normal", "high") else "unavailable"] += 1
        close, adx = row.get("close"), row.get("adx")
        sma20 = (row.get("sma") or {}).get("20")
        ema55 = (row.get("ema") or {}).get("55")
        rel = row.get("relative_volume")
        macd_value = row.get("macd")
        if macd_value is not None:
            macd_valid += 1
            macd_long += 1 if macd_value == "多" else 0
        if close is not None and sma20 is not None:
            sma20_valid += 1
            above_sma20 += 1 if close > sma20 else 0
        if close is not None and ema55 is not None:
            ema55_valid += 1
            above_ema55 += 1 if close > ema55 else 0
        if adx is not None:
            adx_valid += 1
            adx_values.append(float(adx))
            adx_strong += 1 if float(adx) >= ADX_STRONG else 0
        if rel is not None:
            rel_volumes.append(float(rel))
        if adx is not None and macd_value is not None:
            counted += 1
    long_breakouts = breakout_counts["long_20"] + breakout_counts["long_55"]
    short_breakouts = breakout_counts["short_20"] + breakout_counts["short_55"]
    macd_long_pct = _pct(macd_long, macd_valid) or 0.0
    above_ema55_pct = _pct(above_ema55, ema55_valid) or 0.0
    # Centred breakout balance: 50 is neutral, so a one-sided tape can no longer
    # drag the temperature below zero and get clipped into a floor of 0.
    breakout_balance_pct = _breakout_balance(long_breakouts, short_breakouts)
    w_macd, w_ema55, w_breakout = _TEMPERATURE_WEIGHTS
    temperature = w_macd * macd_long_pct + w_ema55 * above_ema55_pct + w_breakout * breakout_balance_pct
    total = max(len(rows), 1)
    return {
        "as_of": as_of,
        "generated_at": generated_at,
        "rating_dist": ratings,
        "breakout_counts": breakout_counts,
        "volatility_counts": volatility_counts,
        "breadth": {
            "above_sma20_pct": _pct(above_sma20, sma20_valid),
            "above_ema55_pct": _pct(above_ema55, ema55_valid),
            "macd_long_pct": _pct(macd_long, macd_valid),
            "adx_strong_pct": _pct(adx_strong, adx_valid),
            "samples": {
                "above_sma20": sma20_valid,
                "above_ema55": ema55_valid,
                "macd_long": macd_valid,
                "adx_strong": adx_valid,
            },
            "degraded": min(macd_valid, sma20_valid, ema55_valid, adx_valid) / total
            < DEGRADED_MIN_VALID_RATIO,
        },
        "breakout_balance_pct": _round1(breakout_balance_pct),
        "median_adx": _round1(statistics.median(adx_values)) if adx_values else None,
        "median_relative_volume": _round1(statistics.median(rel_volumes)) if rel_volumes else None,
        "temperature_score": _round1(min(100.0, max(0.0, temperature))),
        "triggered_count": triggered,
        # The desk only executes A/B-grade triggers; expose that count so the
        # thermometer and the desk cannot report different "triggered" totals.
        "triggered_ab_count": triggered_ab,
        "near_count": near,
        "counted_rows": counted,
        "market_regime": {
            "counts": regime_counts,
            "dominant": _dominant(regime_counts),
            "applicable_count": applicable,
            "mean_confidence": (
                _round1(confidence_total / confidence_rows) if confidence_rows else None
            ),
        },
        "data_health": data_health,
    }


def _dominant(counts: Mapping[str, int]) -> str | None:
    """Most frequent state; ties resolve alphabetically so the label is stable."""

    if not counts:
        return None
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def append_history(path: Path, record: dict, *, max_days: int = 250) -> dict:
    """Append (or same-day replace) one temperature record; keep the newest max_days.

    A corrupted history file is renamed aside (.corrupt-<timestamp>) and
    rebuilt from the single new record instead of failing the run.
    """

    records: list[dict] = []
    rebuilt = False
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            records = list(payload.get("records") or [])
        except (json.JSONDecodeError, OSError, AttributeError, TypeError):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            path.rename(path.with_name(path.name + f".corrupt-{stamp}"))
            records = []
            rebuilt = True
    as_of = record["as_of"]
    records = [item for item in records if item.get("as_of") != as_of]
    records.append(dict(record))
    records.sort(key=lambda item: str(item.get("as_of")))
    records = records[-max_days:]
    path.write_text(
        json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "records": records}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"appended": True, "rebuilt": rebuilt, "records": len(records)}


def _pct(numerator: int, denominator: int) -> float | None:
    """Ratio in percent over the metric's own valid sample (None when empty)."""

    if denominator <= 0:
        return None
    return _round1(numerator / denominator * 100.0)


def _breakout_balance(long_count: int, short_count: int) -> float:
    """Map net breakout direction onto 0..100 with 50 as neutral."""

    total = long_count + short_count
    if total <= 0:
        return 50.0
    return 50.0 + (long_count - short_count) / total * 50.0


def _round1(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)
