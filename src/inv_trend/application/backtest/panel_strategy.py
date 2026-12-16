"""Replay the decision panel score as a strategy, so the desk has its own P&L.

The panel (rating + turtle trigger) was previously only validated by inspection.
This module walks the same causal D1 bars the panel uses, takes an A-grade
turtle breakout at the next open, sizes it on 2N risk, and stops out or times
out.  It is a research backtest: next-bar fills, no queue or partial fills.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from inv_trend.application.backtest.metrics import performance_metrics
from inv_trend.core.strategy.daily.strategy_checks import (
    analyze_prepared_strategy_checks,
    prepare_daily_strategy_checks,
    turtle_entry_periods,
)


@dataclass(frozen=True)
class PanelBacktestConfig:
    """Costs and sizing are explicit so a run can never silently assume zero."""

    equity: float = 100_000.0
    risk_pct: float = 0.005
    stop_n: float = 2.0
    max_hold_bars: int = 20
    commission_bps: float = 10.0
    slippage_bps: float = 5.0
    warmup_bars: int = 200
    #: extra bars between the signal bar and the fill (stress: latency)
    delay_bars: int = 0

    def __post_init__(self) -> None:
        if self.equity <= 0 or self.risk_pct <= 0 or self.stop_n <= 0:
            raise ValueError("equity, risk_pct and stop_n must be positive")
        if self.max_hold_bars < 1 or self.warmup_bars < 1:
            raise ValueError("max_hold_bars and warmup_bars must be >= 1")
        if self.delay_bars < 0:
            raise ValueError("delay_bars cannot be negative")
        if self.commission_bps < 0 or self.slippage_bps < 0:
            raise ValueError("costs cannot be negative")


@dataclass
class _Position:
    side: str
    qty: int
    entry_price: float
    entry_index: int
    stop: float
    entry_cost: float
    bars_held: int = 0


def _triggered(row: pd.Series, config: Any, direction: str) -> bool:
    close = row.get("close")
    if close is None or pd.isna(close):
        return False
    for period in turtle_entry_periods(config):
        key = f"channel_high_{period}" if direction == "long" else f"channel_low_{period}"
        level = row.get(key)
        if level is None or pd.isna(level):
            continue
        if (direction == "long" and close > level) or (direction == "short" and close < level):
            return True
    return False


def run_panel_backtest(
    bars: pd.DataFrame,
    config: Any,
    *,
    settings: PanelBacktestConfig | None = None,
    symbol: str = "",
) -> dict[str, Any]:
    """Walk the panel state bar by bar and return metrics, trades and the curve."""

    settings = settings or PanelBacktestConfig()
    if not isinstance(bars, pd.DataFrame):
        raise TypeError("bars must be a pandas DataFrame")
    if not isinstance(bars.index, pd.DatetimeIndex):
        raise TypeError("bars require a DatetimeIndex")
    if len(bars) <= settings.warmup_bars + 1:
        raise ValueError("not enough bars for the configured warmup")

    prepared = prepare_daily_strategy_checks(
        bars, config, session_anchor=bars.index[-1]
    )
    base = prepared.base
    commission = settings.commission_bps / 10_000.0
    slippage = settings.slippage_bps / 10_000.0

    equity = float(settings.equity)
    peak_equity = equity
    curve: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    position: _Position | None = None

    for i in range(settings.warmup_bars, len(base) - 1):
        state = analyze_prepared_strategy_checks(prepared, position=i)
        row = base.iloc[i]
        rating = state.get("rating") or {}
        atr = row.get("atr")
        entry_offset = 1 + settings.delay_bars
        next_open = (
            base.iloc[i + entry_offset].get("open") if i + entry_offset < len(base) else None
        )

        if position is not None:
            position.bars_held += 1
            low, high = row.get("low"), row.get("high")
            closed = False
            if position.side == "long" and low is not None and low <= position.stop:
                fill = position.stop * (1.0 - slippage)
                closed = True
            elif position.side == "short" and high is not None and high >= position.stop:
                fill = position.stop * (1.0 + slippage)
                closed = True
            elif position.bars_held >= settings.max_hold_bars:
                fill = float(row.get("close"))
                closed = True
            if closed:
                exit_cost = abs(fill * position.qty) * commission
                pnl = (
                    (fill - position.entry_price) * position.qty
                    if position.side == "long"
                    else (position.entry_price - fill) * position.qty
                )
                pnl -= exit_cost + position.entry_cost
                equity += pnl
                trades.append(
                    {
                        "symbol": symbol,
                        "side": position.side,
                        "qty": position.qty,
                        "entry_time": base.index[position.entry_index].isoformat(),
                        "exit_time": base.index[i].isoformat(),
                        "entry_price": round(position.entry_price, 4),
                        "exit_price": round(float(fill), 4),
                        "bars_held": position.bars_held,
                        "holding_bars": position.bars_held,
                        "notional_at_exit": round(abs(float(fill) * position.qty), 2),
                        "total_cost": round(exit_cost + position.entry_cost, 2),
                        "pnl": round(pnl, 2),
                        "exit_reason": "stop" if position.bars_held < settings.max_hold_bars else "time",
                    }
                )
                position = None

        if position is None:
            direction = str(rating.get("direction") or "")
            grade = str(rating.get("grade") or "")
            if (
                grade == "A"
                and direction in {"long", "short"}
                and atr is not None
                and not pd.isna(atr)
                and atr > 0
                and next_open is not None
                and not pd.isna(next_open)
                and _triggered(row, config, direction)
            ):
                fill = float(next_open) * (1.0 + slippage if direction == "long" else 1.0 - slippage)
                qty = int((equity * settings.risk_pct) // (settings.stop_n * float(atr)))
                if qty > 0:
                    stop = (
                        fill - settings.stop_n * float(atr)
                        if direction == "long"
                        else fill + settings.stop_n * float(atr)
                    )
                    position = _Position(
                        side=direction,
                        qty=qty,
                        entry_price=fill,
                        entry_index=i + entry_offset,
                        stop=stop,
                        entry_cost=abs(fill * qty) * commission,
                    )

        mark = float(row.get("close"))
        unrealized = 0.0
        if position is not None:
            unrealized = (
                (mark - position.entry_price) * position.qty
                if position.side == "long"
                else (position.entry_price - mark) * position.qty
            )
        peak_equity = max(peak_equity, equity + unrealized)
        curve.append(
            {
                "timestamp": base.index[i].isoformat(),
                "equity": round(equity + unrealized, 2),
                "drawdown": round((equity + unrealized) / peak_equity - 1.0, 6),
                "position": 0 if position is None else (1 if position.side == "long" else -1),
            }
        )

    curve_series = pd.Series(
        [row["equity"] for row in curve],
        index=pd.DatetimeIndex([row["timestamp"] for row in curve]),
        name="equity",
    )
    trade_frame = pd.DataFrame(trades)
    metrics, unavailable = performance_metrics(curve_series, trade_frame)
    return {
        "schema": "panel_backtest/v1",
        "symbol": symbol,
        "bars": len(base),
        "evaluated_bars": len(curve),
        "start": base.index[0].isoformat(),
        "end": base.index[-1].isoformat(),
        "settings": {
            "equity": settings.equity,
            "risk_pct": settings.risk_pct,
            "stop_n": settings.stop_n,
            "max_hold_bars": settings.max_hold_bars,
            "commission_bps": settings.commission_bps,
            "slippage_bps": settings.slippage_bps,
            "warmup_bars": settings.warmup_bars,
            "delay_bars": settings.delay_bars,
        },
        "metrics": metrics,
        "unavailable": unavailable,
        "trades": trades,
        "equity_curve": curve,
    }


def load_bars(path: str | Any, symbol: str) -> pd.DataFrame:
    """Read one symbol from a backtest-ready CSV/Parquet and normalise the index."""

    from pathlib import Path

    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"回测数据不存在：{target}")
    frame = pd.read_parquet(target) if target.suffix == ".parquet" else pd.read_csv(target)
    if "symbol" in frame and symbol:
        frame = frame[frame["symbol"].astype(str) == symbol]
    if frame.empty:
        raise ValueError(f"数据中没有 {symbol}")
    stamp = "timestamp" if "timestamp" in frame else "date"
    index = pd.to_datetime(frame[stamp], utc=True)
    frame = frame.drop(columns=[stamp]).set_index(index).sort_index()
    frame.index.name = "timestamp"
    return frame


def save_artifact(result: Mapping[str, Any], path: str | Any) -> Any:
    """Write the run next to the equity curve; the panel desk reads this file."""

    import json
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def summarize_artifacts(paths: Any) -> dict[str, Any]:
    """Aggregate per-symbol panel runs into one comparable table."""

    import json
    from pathlib import Path

    rows: list[dict[str, Any]] = []
    for item in paths:
        target = Path(item)
        if not target.is_file():
            continue
        payload = json.loads(target.read_text(encoding="utf-8"))
        if payload.get("schema") != "panel_backtest/v1":
            continue
        metrics = payload.get("metrics") or {}
        rows.append(
            {
                "symbol": payload.get("symbol") or target.stem,
                "artifact": str(target),
                "bars": payload.get("evaluated_bars"),
                "trades": len(payload.get("trades") or []),
                "total_return": metrics.get("total_return"),
                "cagr": metrics.get("annualized_return"),
                "sharpe_ratio": metrics.get("sharpe_ratio"),
                "max_drawdown": metrics.get("max_drawdown"),
            }
        )
    rows.sort(key=lambda row: (row["sharpe_ratio"] is None, -(row["sharpe_ratio"] or 0.0)))
    sharpes = [row["sharpe_ratio"] for row in rows if row["sharpe_ratio"] is not None]
    returns = [row["total_return"] for row in rows if row["total_return"] is not None]
    return {
        "schema": "panel_backtest_summary/v1",
        "runs": len(rows),
        "median_sharpe": sorted(sharpes)[len(sharpes) // 2] if sharpes else None,
        "median_total_return": sorted(returns)[len(returns) // 2] if returns else None,
        "rows": rows,
        "note": "研究口径：下一根开盘成交、按 2N 风险定量，不含队列/部分成交/真实冲击成本",
    }


def _utc_timestamp(value: Any) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def split_windows(
    bars: pd.DataFrame,
    *,
    train_end: str,
    validation_end: str,
) -> dict[str, pd.DataFrame]:
    """Chronological train / validation / holdout split, no shuffling."""

    if not isinstance(bars.index, pd.DatetimeIndex):
        raise TypeError("bars require a DatetimeIndex")
    train_stop = _utc_timestamp(train_end)
    valid_stop = _utc_timestamp(validation_end)
    if not train_stop < valid_stop:
        raise ValueError("train_end must be before validation_end")
    train = bars[bars.index <= train_stop]
    validation = bars[(bars.index > train_stop) & (bars.index <= valid_stop)]
    holdout = bars[bars.index > valid_stop]
    if min(len(train), len(validation), len(holdout)) == 0:
        raise ValueError("each window needs at least one bar")
    return {"train": train, "validation": validation, "holdout": holdout}


def stress_matrix(
    bars: pd.DataFrame,
    config: Any,
    *,
    base: PanelBacktestConfig | None = None,
    symbol: str = "",
) -> dict[str, Any]:
    """Re-run the same rules under cost, slippage and latency stress."""

    base = base or PanelBacktestConfig()
    scenarios = {
        "base": base,
        "costs_x2": PanelBacktestConfig(**{**base.__dict__, "commission_bps": base.commission_bps * 2, "slippage_bps": base.slippage_bps * 2}),
        "delay_1_bar": PanelBacktestConfig(**{**base.__dict__, "delay_bars": base.delay_bars + 1}),
        "costs_x2_delay_1": PanelBacktestConfig(**{**base.__dict__, "commission_bps": base.commission_bps * 2, "slippage_bps": base.slippage_bps * 2, "delay_bars": base.delay_bars + 1}),
    }
    runs = {
        name: run_panel_backtest(bars, config, settings=settings, symbol=symbol)["metrics"]
        for name, settings in scenarios.items()
    }
    base_return = runs["base"].get("total_return") or 0.0
    worst = min((run.get("total_return") or 0.0) for run in runs.values())
    return {
        "schema": "panel_stress/v1",
        "symbol": symbol,
        "scenarios": runs,
        "base_total_return": base_return,
        "worst_total_return": worst,
        "return_retention": (worst / base_return) if base_return > 0 else None,
        "note": "费用×2、滑点×2、成交延迟 1 根 K 线；研究口径，不含队列与冲击成本",
    }
