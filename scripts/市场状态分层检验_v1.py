"""Regime-conditional forward-return study for the US top-100 universe.

Answers one question with data instead of opinion: do the market-state labels
separate subsequent returns?  For every completed bar from 2025-01-01 onward it
classifies the tape with inv_trend.core.regime (causal: only bars up to and
including that bar) and measures the next 5 and 20 sessions.

The study is deliberately simple - equal weight, no costs, overlapping windows -
and says so in the output.  It is evidence about the state layer's information
content, not a strategy P&L claim.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
UNIVERSE = ROOT / "config" / "universes" / "qqq_spy_top100_20261023.json"
SPEC = importlib.util.spec_from_file_location("us_top100", ROOT / "scripts" / "美股前100指标.py")
SNAPSHOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SNAPSHOT)


def _closes_for(base: pd.DataFrame, position: int) -> list[float]:
    start = max(0, position - 20)
    return [float(value) for value in base["close"].iloc[start: position + 1]]


def _study_symbol(symbol: str, frame: pd.DataFrame, config, *, start: str) -> list[dict]:
    from inv_trend.core.strategy.daily.strategy_checks import prepare_daily_strategy_checks
    from inv_trend.core.regime import RegimeThresholds, assess_regime_from_row

    bars = frame.loc[frame.index >= pd.Timestamp(start, tz="UTC")]
    if len(bars) < 260:
        return []
    checks = prepare_daily_strategy_checks(bars, config, session_anchor=bars.index[0])
    base = checks.base
    periods = sorted(config.sma_periods)
    closes = base["close"].to_numpy()
    out: list[dict] = []
    for position in range(60, len(base) - 20):
        row = base.iloc[position]
        if not math.isfinite(float(row["close"])):
            continue
        verdict = assess_regime_from_row(
            row,
            ma_short_period=periods[-2],
            ma_long_period=periods[-1],
            closes=_closes_for(base, position),
            thresholds=RegimeThresholds(
                adx_weak=float(config.adx_threshold),
                adx_strong=float(config.adx_threshold) + 10.0,
                atr_low_percentile=float(config.atr_normal_percentile_low),
                atr_high_percentile=float(config.atr_normal_percentile_high),
            ),
        )
        if verdict.confidence < 0.5:
            continue
        close = float(row["close"])
        out.append({
            "symbol": symbol,
            "as_of": str(base.index[position].date()),
            "regime": verdict.regime,
            "direction": verdict.direction,
            "forward_5": float(closes[position + 5] / close - 1.0),
            "forward_20": float(closes[position + 20] / close - 1.0),
        })
    return out


def _summary(records: list[dict], key: str) -> dict:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        buckets[record[key]].append(record)
    summary = {}
    for name, items in sorted(buckets.items()):
        f5 = [item["forward_5"] for item in items if math.isfinite(item["forward_5"])]
        f20 = [item["forward_20"] for item in items if math.isfinite(item["forward_20"])]
        if not f5 or not f20:
            continue
        signed = [
            item["forward_20"] if item["direction"] == "long" else -item["forward_20"]
            for item in items
            if item["direction"] in ("long", "short") and math.isfinite(item["forward_20"])
        ]
        summary[name] = {
            "samples": len(items),
            "mean_forward_5_pct": round(statistics.fmean(f5) * 100.0, 3),
            "mean_forward_20_pct": round(statistics.fmean(f20) * 100.0, 3),
            "hit_rate_20_pct": round(sum(1 for value in f20 if value > 0) / len(f20) * 100.0, 1),
            "stdev_20_pct": round(statistics.pstdev(f20) * 100.0, 3),
            "direction_hit_rate_pct": (
                round(sum(1 for value in signed if value > 0) / len(signed) * 100.0, 1)
                if signed else None
            ),
        }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--as-of", default="2026-11-11")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", default="artifacts/市场状态分层检验_v1.json")
    args = parser.parse_args()

    from inv_trend.application.strategy_config import load_resolved_run_config
    from inv_trend.data.config import load_instruments
    from inv_trend.data.providers import YahooChartProvider
    from inv_trend.data.snapshot import resolve_snapshot_bars

    config = load_resolved_run_config().daily_checks
    instruments = load_instruments()
    universe = json.loads(UNIVERSE.read_text(encoding="utf-8"))
    symbols = []
    for member in universe.get("members") or []:
        symbol = member.get("symbol") if isinstance(member, dict) else member
        if symbol in instruments and symbol not in symbols:
            symbols.append(symbol)
    if args.limit:
        symbols = symbols[: args.limit]

    service = SNAPSHOT._local_service()
    provider = YahooChartProvider(timeout=25, retries=2)
    window = SNAPSHOT.resolve_window(datetime.now(timezone.utc), args.as_of, completed_only=True)
    end = window["fetch_end"]
    start = datetime(2023, 1, 1, tzinfo=timezone.utc)
    records: list[dict] = []
    used = 0
    for index, symbol in enumerate(symbols, 1):
        try:
            resolved = resolve_snapshot_bars(
                symbol=symbol, instrument=instruments[symbol], service=service,
                provider=provider, start=start, end=end,
                cache_root=SNAPSHOT.CACHE_ROOT, refresh=False,
            )
        except Exception as exc:  # a missing symbol must not abort the study
            print(f"{index}/{len(symbols)} SKIP {symbol} {exc}", flush=True)
            continue
        raw = SNAPSHOT.clip_fetch(resolved.frame, end)
        used_bars, _counts = SNAPSHOT.select_completed_bars(
            raw, instruments[symbol], "D1", provider.name,
            now=window["completeness_now"], completed_only=True,
        )
        rows = _study_symbol(symbol, SNAPSHOT._feature_frame(used_bars), config, start=args.start)
        if rows:
            records.extend(rows)
            used += 1
        print(f"{index}/{len(symbols)} {symbol} rows={len(rows)}", flush=True)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "universe": universe.get("id"),
        "symbols_used": used,
        "samples": len(records),
        "window": {"start": args.start, "horizons": [5, 20]},
        "by_regime": _summary(records, "regime"),
        "by_direction": _summary(records, "direction"),
        "caveats": [
            "equal weight, no transaction costs, overlapping windows",
            "state labels use only bars up to the classification date",
            "information content only; not a P&L claim",
        ],
    }
    target = ROOT / args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary["by_regime"], ensure_ascii=False, indent=2))
    print(f"written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
