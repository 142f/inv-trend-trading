"""核心数据集助手的纯函数合同（此前 29.9% 覆盖）。"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from inv_trend.adapters.multi_asset.data import core_dataset as core


def test_build_asset_specs_fills_risk_fields_from_symbol():
    specs = core.build_asset_specs(["XAUUSD", "BTCUSDT"])
    assert set(specs) == {"XAUUSD", "BTCUSDT"}
    spec = specs["XAUUSD"]
    assert spec.symbol == "XAUUSD"
    assert spec.point_value == 1.0 and spec.qty_step == 1.0 and spec.min_qty == 0.0
    assert spec.can_long is True and spec.can_short is True
    assert spec.max_units >= 1
    assert spec.max_symbol_1n_risk_pct > 0


def _result(trades: pd.DataFrame, equity: pd.Series, orders: pd.DataFrame):
    return SimpleNamespace(
        trades=trades,
        equity_curve=equity,
        orders=orders,
        metrics={"total_return": 0.25, "trade_count": 99},
    )


def test_summarize_backtest_result_computes_payoff_and_holding_days():
    trades = pd.DataFrame(
        {
            "pnl": [10.0, -5.0],
            "entry_time": ["2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z"],
            "exit_time": ["2026-01-02T00:00:00Z", "2026-01-06T00:00:00Z"],
        }
    )
    equity = pd.Series([100.0, 105.0])
    orders = pd.DataFrame({"time": ["2026-01-01"]})
    summary = core.summarize_backtest_result(_result(trades, equity, orders))
    assert summary["total_return"] == 0.25
    assert summary["trade_count"] == 2  # 覆盖 metrics 里的旧值
    assert summary["win_rate"] == pytest.approx(0.5)
    assert summary["payoff_ratio"] == pytest.approx(2.0)
    assert summary["avg_holding_days"] == pytest.approx(2.0)
    assert summary["final_equity"] == pytest.approx(105.0)
    assert summary["signal_count"] == 1
    assert summary["daily_curve_path"] == "daily_equity_curve.csv"


def test_summarize_backtest_result_handles_empty_trades():
    summary = core.summarize_backtest_result(
        _result(pd.DataFrame(columns=["pnl", "entry_time", "exit_time"]), pd.Series(dtype=float), pd.DataFrame())
    )
    assert summary["trade_count"] == 0
    assert summary["win_rate"] == 0.0
    assert summary["payoff_ratio"] == 0.0
    assert summary["final_equity"] == 0.0


def test_compare_summaries_reports_deltas_and_flags_changes():
    same = core.compare_summaries({"cagr": 0.1}, {"cagr": 0.1})
    assert same["changed"] is False
    assert same["metrics"]["cagr"] == {"before": 0.1, "after": 0.1, "delta": 0.0}
    assert "回测一致" in same["difference_reason"]

    changed = core.compare_summaries({"cagr": 0.1}, {"cagr": 0.2})
    assert changed["changed"] is True
    assert changed["metrics"]["cagr"]["delta"] == pytest.approx(0.1)
    assert "请结合质量报告检查" in changed["difference_reason"]
    # 缺失键按 0 处理，不会抛异常
    missing = core.compare_summaries({}, {"sharpe_like": 1.0})
    assert missing["metrics"]["sharpe_like"]["before"] == 0.0


def test_build_daily_equity_curve_resamples_and_fills_first_return():
    index = pd.to_datetime(["2026-01-01T01:00:00Z", "2026-01-01T05:00:00Z", "2026-01-02T01:00:00Z"])
    curve = core.build_daily_equity_curve(pd.Series([100.0, 110.0, 121.0], index=index))
    assert list(curve.columns) == ["date", "equity", "daily_return"]
    assert list(curve["equity"]) == [110.0, 121.0]
    assert curve["daily_return"].iloc[0] == 0.0
    assert curve["daily_return"].iloc[1] == pytest.approx(0.1)


def test_build_signal_table_sorts_and_keeps_known_columns():
    orders = pd.DataFrame(
        {
            "time": ["2026-01-02", "2026-01-01"],
            "symbol": ["A", "A"],
            "action": ["exit", "entry"],
            "side": ["long", "long"],
            "reason": ["x", "y"],
            "fill_price": [2.0, 1.0],
            "system": ["turtle", "turtle"],
            "noise": [1, 2],
        }
    )
    table = core.build_signal_table(orders)
    assert list(table["action"]) == ["entry", "exit"]
    assert "noise" not in table.columns
    assert table.index.tolist() == [0, 1]

    empty = core.build_signal_table(pd.DataFrame())
    assert list(empty.columns) == ["time", "symbol", "action", "side", "reason", "fill_price"]
    assert empty.empty


def test_build_contribution_table_groups_by_symbol():
    trades = pd.DataFrame(
        {
            "symbol": ["A", "A", "B"],
            "pnl": [10.0, -4.0, 1.0],
        }
    )
    table = core.build_contribution_table(trades)
    assert list(table["symbol"]) == ["A", "B"]  # 按 net_pnl 降序
    assert list(table["net_pnl"]) == [6.0, 1.0]
    assert list(table["trade_count"]) == [2, 1]
    assert table["win_rate"].iloc[0] == pytest.approx(0.5)

    empty = core.build_contribution_table(pd.DataFrame())
    assert list(empty.columns) == ["symbol", "net_pnl", "trade_count", "win_rate"]
