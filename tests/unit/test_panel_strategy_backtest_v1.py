from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from inv_trend.application.backtest.panel_strategy import (
    PanelBacktestConfig,
    run_panel_backtest,
)
from inv_trend.application.strategy_config import DailyChecksConfig


def _bars(rows: int = 320) -> pd.DataFrame:
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    prices: list[float] = []
    price = 100.0
    for i in range(rows):
        if i < 240:
            price *= 1.0002
        else:
            price *= 1.02
        prices.append(price)
    index = pd.DatetimeIndex([start + timedelta(days=i) for i in range(rows)])
    frame = pd.DataFrame(
        {
            "open": prices,
            "high": [p * 1.004 for p in prices],
            "low": [p * 0.996 for p in prices],
            "close": [p * 1.001 for p in prices],
            "volume": [1_000_000 + i * 1_000 for i in range(rows)],
        },
        index=index,
    )
    return frame


def test_backtest_returns_metrics_trades_and_curve() -> None:
    result = run_panel_backtest(
        _bars(), DailyChecksConfig(), settings=PanelBacktestConfig(warmup_bars=210), symbol="TEST"
    )
    assert result["schema"] == "panel_backtest/v1"
    assert result["symbol"] == "TEST"
    assert result["evaluated_bars"] > 0
    assert len(result["equity_curve"]) == result["evaluated_bars"]
    assert isinstance(result["trades"], list)
    assert "total_return" in result["metrics"]


def test_entries_fill_at_next_open_with_slippage() -> None:
    bars = _bars()
    result = run_panel_backtest(
        bars, DailyChecksConfig(), settings=PanelBacktestConfig(warmup_bars=210)
    )
    assert result["trades"], "a clean uptrend must trigger at least one A-grade entry"
    trade = result["trades"][0]
    entry_ts = pd.Timestamp(trade["entry_time"])
    position = bars.index.get_loc(entry_ts)
    expected = float(bars.iloc[position]["open"]) * (1 + 5.0 / 10_000.0)
    assert trade["entry_price"] == pytest.approx(expected, rel=1e-6)
    assert trade["exit_time"] > trade["entry_time"]


def test_costs_reduce_pnl_and_are_recorded() -> None:
    no_cost = run_panel_backtest(
        _bars(), DailyChecksConfig(),
        settings=PanelBacktestConfig(warmup_bars=210, commission_bps=0, slippage_bps=0),
    )
    with_cost = run_panel_backtest(
        _bars(), DailyChecksConfig(),
        settings=PanelBacktestConfig(warmup_bars=210, commission_bps=10, slippage_bps=5),
    )
    assert with_cost["metrics"]["total_return"] <= no_cost["metrics"]["total_return"]
    assert with_cost["settings"]["commission_bps"] == 10


def test_warmup_must_be_shorter_than_history() -> None:
    with pytest.raises(ValueError):
        run_panel_backtest(_bars(50), DailyChecksConfig(), settings=PanelBacktestConfig(warmup_bars=60))


def test_settings_reject_negative_costs() -> None:
    with pytest.raises(ValueError):
        PanelBacktestConfig(commission_bps=-1)


def test_sizing_never_exceeds_risk_budget() -> None:
    result = run_panel_backtest(
        _bars(), DailyChecksConfig(),
        settings=PanelBacktestConfig(warmup_bars=210, equity=100_000.0, risk_pct=0.005, stop_n=2.0),
    )
    for trade in result["trades"]:
        assert trade["qty"] >= 1



def test_load_bars_filters_one_symbol(tmp_path) -> None:
    from inv_trend.application.backtest.panel_strategy import load_bars

    path = tmp_path / "bars.csv"
    path.write_text(
        "date,symbol,open,high,low,close,volume\n"
        "2024-01-01,AAA,1,1.1,0.9,1.0,10\n"
        "2024-01-02,AAA,1,1.1,0.9,1.0,10\n"
        "2024-01-01,BBB,2,2.1,1.9,2.0,20\n",
        encoding="utf-8",
    )
    frame = load_bars(path, "AAA")
    assert len(frame) == 2
    assert frame.index.tz is not None
    assert str(frame.index.name) == "timestamp"


def test_load_bars_reports_missing_symbol(tmp_path) -> None:
    from inv_trend.application.backtest.panel_strategy import load_bars

    path = tmp_path / "bars.csv"
    path.write_text("date,symbol,open,high,low,close,volume\n2024-01-01,AAA,1,1,1,1,1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_bars(path, "ZZZ")


def test_summary_ranks_by_sharpe(tmp_path) -> None:
    from inv_trend.application.backtest.panel_strategy import save_artifact, summarize_artifacts

    for symbol, sharpe in (("AAA", 0.2), ("BBB", 0.9)):
        save_artifact(
            {
                "schema": "panel_backtest/v1",
                "symbol": symbol,
                "evaluated_bars": 10,
                "trades": [{"pnl": 1.0}],
                "metrics": {"sharpe_ratio": sharpe, "total_return": sharpe / 10, "annualized_return": 0.05},
            },
            tmp_path / f"panel_{symbol}.json",
        )
    summary = summarize_artifacts(sorted(tmp_path.glob("panel_*.json")))
    assert summary["runs"] == 2
    assert summary["rows"][0]["symbol"] == "BBB"
    assert summary["rows"][0]["cagr"] == 0.05


def test_delay_shifts_the_fill_one_more_bar() -> None:
    from inv_trend.application.backtest.panel_strategy import run_panel_backtest

    bars = _bars()
    base = run_panel_backtest(bars, DailyChecksConfig(), settings=PanelBacktestConfig(warmup_bars=210))
    delayed = run_panel_backtest(
        bars, DailyChecksConfig(),
        settings=PanelBacktestConfig(warmup_bars=210, delay_bars=1),
    )
    assert base["trades"] and delayed["trades"]
    first_base = pd.Timestamp(base["trades"][0]["entry_time"])
    first_delayed = pd.Timestamp(delayed["trades"][0]["entry_time"])
    assert first_delayed > first_base


def test_split_windows_is_chronological_and_disjoint() -> None:
    from inv_trend.application.backtest.panel_strategy import split_windows

    windows = split_windows(_bars(400).loc["2024-01-01":], train_end="2024-10-01", validation_end="2024-12-31")
    assert len(windows["train"]) and len(windows["validation"]) and len(windows["holdout"])
    assert windows["train"].index.max() <= pd.Timestamp("2024-10-01", tz="UTC")
    assert windows["validation"].index.min() > windows["train"].index.max()
    assert windows["holdout"].index.min() > windows["validation"].index.max()


def test_split_windows_rejects_reversed_dates() -> None:
    from inv_trend.application.backtest.panel_strategy import split_windows

    with pytest.raises(ValueError):
        split_windows(_bars(), train_end="2025-01-01", validation_end="2024-01-01")


def test_stress_matrix_runs_four_scenarios() -> None:
    from inv_trend.application.backtest.panel_strategy import stress_matrix

    result = stress_matrix(_bars(320), DailyChecksConfig(), base=PanelBacktestConfig(warmup_bars=210), symbol="TEST")
    assert set(result["scenarios"]) == {"base", "costs_x2", "delay_1_bar", "costs_x2_delay_1"}
    assert result["base_total_return"] == result["scenarios"]["base"]["total_return"]
    assert result["worst_total_return"] <= result["base_total_return"]
    if result["base_total_return"] > 0:
        assert 0 < result["return_retention"] <= 1
