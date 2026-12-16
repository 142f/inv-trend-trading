"""Measure how many state flips the confirmation rule removes.

Fixed window, fixed universe slice, one definition of a switch: a day where the
state differs from the previous day's state for the same symbol.  Raw = one-bar
classification (the historical behaviour); confirmed = 2-bar rule used by the
decision desk.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
UNIVERSE = ROOT / "config" / "universes" / "qqq_spy_top100_20261023.json"
SPEC = importlib.util.spec_from_file_location("us_top100", ROOT / "scripts" / "美股前100指标.py")
SNAPSHOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SNAPSHOT)


def _switches(states: list[str]) -> int:
    return sum(1 for left, right in zip(states, states[1:]) if left != right)


def _study(symbol: str, frame: pd.DataFrame, config, *, start: str, confirm: int) -> dict | None:
    from inv_trend.core.regime import RegimeThresholds, assess_regime_from_row, stabilize_states
    from inv_trend.core.strategy.daily.strategy_checks import prepare_daily_strategy_checks

    bars = frame.loc[frame.index >= pd.Timestamp(start, tz="UTC")]
    if len(bars) < 60:
        return None
    checks = prepare_daily_strategy_checks(bars, config, session_anchor=bars.index[0])
    base = checks.base
    periods = sorted(config.sma_periods)
    thresholds = RegimeThresholds(
        adx_weak=float(config.adx_threshold),
        adx_strong=float(config.adx_threshold) + 10.0,
        atr_low_percentile=float(config.atr_normal_percentile_low),
        atr_high_percentile=float(config.atr_normal_percentile_high),
        efficiency_window=20,
        confirm_bars=confirm,
    )
    raw: list[str] = []
    for position in range(len(base)):
        verdict = assess_regime_from_row(
            base.iloc[position],
            ma_short_period=periods[-2],
            ma_long_period=periods[-1],
            closes=list(base["close"].iloc[max(0, position - 20): position + 1]),
            thresholds=thresholds,
        )
        raw.append(verdict.regime)
    confirmed = stabilize_states(raw, confirm_bars=confirm)
    return {
        "symbol": symbol,
        "bars": len(raw),
        "raw_switches": _switches(raw),
        "confirmed_switches": _switches(confirmed),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--confirm", type=int, default=2)
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--output", default="artifacts/状态滞回评估_v1.json")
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
    window = SNAPSHOT.resolve_window(datetime.now(timezone.utc), "2026-11-11", completed_only=True)
    end = window["fetch_end"]
    start = datetime(2023, 1, 1, tzinfo=timezone.utc)
    rows: list[dict] = []
    for index, symbol in enumerate(symbols, 1):
        try:
            resolved = resolve_snapshot_bars(
                symbol=symbol, instrument=instruments[symbol], service=service,
                provider=provider, start=start, end=end,
                cache_root=SNAPSHOT.CACHE_ROOT, refresh=False,
            )
            raw = SNAPSHOT.clip_fetch(resolved.frame, end)
            used, _counts = SNAPSHOT.select_completed_bars(
                raw, instruments[symbol], "D1", provider.name,
                now=window["completeness_now"], completed_only=True,
            )
        except Exception as exc:
            print(f"{index}/{len(symbols)} SKIP {symbol} {exc}", flush=True)
            continue
        result = _study(symbol, SNAPSHOT._feature_frame(used), config,
                        start=args.start, confirm=args.confirm)
        if result:
            rows.append(result)
        print(f"{index}/{len(symbols)} {symbol} bars={result['bars'] if result else 0}", flush=True)

    raw_total = sum(item["raw_switches"] for item in rows)
    confirmed_total = sum(item["confirmed_switches"] for item in rows)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "window": {"start": args.start, "end": "2026-11-11", "confirm_bars": args.confirm},
        "switch_definition": "state[t] != state[t-1] for the same symbol on consecutive completed D1 bars",
        "symbols": len(rows),
        "bars_total": sum(item["bars"] for item in rows),
        "raw_switches": raw_total,
        "confirmed_switches": confirmed_total,
        "reduction_pct": round((1 - confirmed_total / raw_total) * 100.0, 2) if raw_total else None,
        "per_symbol": rows,
    }
    target = ROOT / args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: summary[key] for key in (
        "symbols", "bars_total", "raw_switches", "confirmed_switches", "reduction_pct")},
        ensure_ascii=False, indent=2))
    print(f"written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
