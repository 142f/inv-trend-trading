"""CLI: 用面板评分跑一次独立回测，产物落 outputs/backtests/panel_*.json。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.application.backtest.panel_strategy import (
    PanelBacktestConfig,
    load_bars,
    run_panel_backtest,
    save_artifact,
    split_windows,
    stress_matrix,
    summarize_artifacts,
)
from inv_trend.application.strategy_config import load_resolved_run_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="面板评分独立回测")
    parser.add_argument("--data", default="", help="backtest_ready CSV/Parquet")
    parser.add_argument("--symbol", default="")
    parser.add_argument("--summary-dir", default="", help="汇总该目录下的 panel_*.json")
    parser.add_argument("--out", default="")
    parser.add_argument("--equity", type=float, default=100_000.0)
    parser.add_argument("--risk-pct", type=float, default=0.005)
    parser.add_argument("--commission-bps", type=float, default=10.0)
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument("--max-hold-bars", type=int, default=20)
    parser.add_argument("--warmup-bars", type=int, default=200)
    parser.add_argument("--stress", action="store_true", help="跑费用×2/滑点×2/延迟 1 根的四种组合")
    parser.add_argument("--oos", nargs=2, metavar=("TRAIN_END", "VALIDATION_END"), default=None,
                        help="按时间切 train/validation/holdout 各跑一次")
    args = parser.parse_args(argv)

    if args.summary_dir:
        folder = Path(args.summary_dir)
        summary = summarize_artifacts(sorted(folder.glob("panel_*.json")))
        out = folder / f"panel_summary_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.json"
        save_artifact(summary, out)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    if not args.data or not args.symbol:
        parser.error("--data 与 --symbol 必填，或使用 --summary-dir")

    bars = load_bars(args.data, args.symbol)
    resolved = load_resolved_run_config()
    settings = PanelBacktestConfig(
        equity=args.equity,
        risk_pct=args.risk_pct,
        commission_bps=args.commission_bps,
        slippage_bps=args.slippage_bps,
        max_hold_bars=args.max_hold_bars,
        warmup_bars=args.warmup_bars,
    )
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if args.oos:
        windows = split_windows(bars, train_end=args.oos[0], validation_end=args.oos[1])
        runs = {}
        for name, frame in windows.items():
            runs[name] = run_panel_backtest(
                frame, resolved.daily_checks, settings=settings, symbol=args.symbol
            )["metrics"]
        result = {
            "schema": "panel_oos/v1",
            "symbol": args.symbol,
            "windows": {name: {"start": frame.index[0].isoformat(), "end": frame.index[-1].isoformat(), "bars": len(frame)}
                        for name, frame in windows.items()},
            "metrics": runs,
            "note": "时间顺序切分，未在 holdout 上重新选参",
        }
        out = Path(args.out) if args.out else ROOT / "outputs" / "backtests" / (
            f"panel_oos_{args.symbol}_{stamp}.json"
        )
        save_artifact(result, out)
        print(json.dumps({"ok": True, "out": str(out), "holdout_sharpe": runs["holdout"].get("sharpe_ratio")}, ensure_ascii=False))
        return 0
    if args.stress:
        result = stress_matrix(bars, resolved.daily_checks, base=settings, symbol=args.symbol)
        out = Path(args.out) if args.out else ROOT / "outputs" / "backtests" / (
            f"panel_stress_{args.symbol}_{stamp}.json"
        )
        save_artifact(result, out)
        print(json.dumps({
            "ok": True,
            "out": str(out),
            "symbol": result["symbol"],
            "worst_total_return": result["worst_total_return"],
            "return_retention": result["return_retention"],
        }, ensure_ascii=False))
        return 0

    result = run_panel_backtest(bars, resolved.daily_checks, settings=settings, symbol=args.symbol)
    out = Path(args.out) if args.out else ROOT / "outputs" / "backtests" / (
        f"panel_{args.symbol}_{stamp}.json"
    )
    save_artifact(result, out)
    print(json.dumps({
        "ok": True,
        "out": str(out),
        "symbol": result["symbol"],
        "bars": result["evaluated_bars"],
        "trades": len(result["trades"]),
        "total_return": result["metrics"].get("total_return"),
        "sharpe_ratio": result["metrics"].get("sharpe_ratio"),
        "max_drawdown": result["metrics"].get("max_drawdown"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
