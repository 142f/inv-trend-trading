"""perpetual_audit/亏损归因：纯描述性统计（不参与决策）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from inv_trend.application.perpetual_audit.亏损归因 import attribute_trades, trade_statistics


def test_trade_statistics_handles_empty_and_one_sided_samples() -> None:
    empty = trade_statistics([])
    assert empty["trade_count"] == 0
    assert empty["win_rate"] is None and empty["profit_factor"] is None

    only_wins = trade_statistics([{"pnl": 1.0}, {"pnl": 2.0}])
    assert only_wins["win_rate"] == 1.0
    assert only_wins["payoff_ratio"] is None      # 没有亏损样本时不给比率
    assert only_wins["profit_factor"] is None


def test_trade_statistics_computes_ratios_on_mixed_samples() -> None:
    stats = trade_statistics([{"pnl": 3.0}, {"pnl": -1.0}, {"pnl": -1.0}])

    assert stats["trade_count"] == 3
    assert stats["win_rate"] == pytest.approx(1 / 3)
    assert stats["payoff_ratio"] == pytest.approx(3.0)
    assert stats["profit_factor"] == pytest.approx(1.5)
    assert stats["expectancy"] == pytest.approx(1 / 3)


def test_attribute_trades_marks_empty_input_with_limit() -> None:
    result = attribute_trades([], {})

    assert result["trades"] == [] and result["breakdowns"] == {}
    assert result["limitations"] == ["NO_COMPLETED_TRADES"]


def _bars(periods: int = 400) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=periods, freq="D")
    close = pd.Series(np.linspace(10.0, 20.0, periods), index=index)
    return pd.DataFrame(
        {"open": close, "high": close + 1.0, "low": close - 1.0, "close": close, "volume": 100.0}
    )


def test_attribute_trades_enriches_a_long_trade_with_excursions() -> None:
    bars = _bars()
    trade = {
        "symbol": "AAA", "side": 1, "system": "fast", "exit_reason": "stop",
        "entry_time": "2024-11-01", "exit_time": "2024-11-08",
        "first_entry_price": 18.0, "exit_price": 19.0,
        "pnl": 1.0, "gross_pnl": 1.2, "total_cost": 0.2, "add_count": 0,
    }

    result = attribute_trades([trade], {"AAA": bars})
    row = result["trades"][0]

    assert row["entry_year"] == 2024
    assert row["entry_regime"] in {"UP", "DOWN"}
    assert row["entry_vol_regime"] in {"HIGH", "NORMAL_OR_LOW"}
    assert row["mfe_price_fraction"] >= 0
    assert row["mae_price_fraction"] <= 0
    assert row["price_giveback_fraction"] >= 0
    assert row["excursion_precision"] == "DAILY_RANGE_INCLUDES_UNKNOWN_INTRADAY_ORDER"
    assert result["fixed_ledger_net_pnl"] == pytest.approx(1.0)
    assert result["fixed_ledger_cost"] == pytest.approx(0.2)
    assert result["fixed_ledger_gross_pnl"] == pytest.approx(1.2)
    assert "symbol" in result["breakdowns"]
    assert result["breakdowns"]["symbol"]["AAA"]["net_pnl"] == pytest.approx(1.0)


def test_attribute_trades_flags_warmup_and_short_trades() -> None:
    bars = _bars(60)
    trade = {
        "symbol": "BBB", "side": -1, "entry_time": "2024-02-01", "exit_time": "2024-02-05",
        "avg_entry": 11.0, "pnl": -0.5,
    }

    row = attribute_trades([trade], {"BBB": bars})["trades"][0]

    assert row["entry_regime"] == "WARMUP_INSUFFICIENT"
    assert row["mfe_price_fraction"] >= 0 and row["mae_price_fraction"] <= 0
    assert "price_giveback_fraction" not in row        # 没有 exit_price 就不算让利


def test_attribute_trades_skips_symbols_without_bars() -> None:
    trade = {"symbol": "CCC", "side": 1, "entry_time": "2024-02-01", "exit_time": "2024-02-05", "pnl": 0.0}

    row = attribute_trades([trade], {})["trades"][0]

    assert "entry_regime" not in row
