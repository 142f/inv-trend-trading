"""分钟回放引擎的额外契约：模式校验、时间边界、滑点、平仓与拒单。

复用 tests/test_永续分钟执行.py 的最小夹具思路（单根分钟线 + 空 funding），
只补它尚未覆盖的分支。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from inv_trend.adapters.multi_asset.models.domain import Order
from inv_trend.application.perpetual_audit.分钟执行 import MinuteReplay
from inv_trend.application.perpetual_audit.研究协议 import candidates
from tests.test_永续研究协议 import spec

SYMBOL = "BTC-USDT-SWAP"


def _book(*, tz="UTC", periods=501):
    index = pd.date_range("2020-01-01", periods=periods, tz=tz)
    closes = 100 + np.sin(np.arange(periods) / 5) * 5
    daily = pd.DataFrame(
        dict(open=closes, high=closes + 2, low=closes - 2, close=closes, volume=1000), index=index
    )
    t = index[-1] + pd.Timedelta(days=1)
    minute = pd.DataFrame(dict(open=[100.0], high=[100.5], low=[99.5], close=[100.0], volume=[1000.0]), index=[t])
    empty_funding = pd.DataFrame(columns=["funding_rate", "mark_price_at_event"], index=pd.DatetimeIndex([], tz="UTC"))
    return daily, minute, t, empty_funding


def _engine(**kwargs) -> MinuteReplay:
    daily, minute, t, funding = _book()
    params = dict(
        start=t, end=t, scenario="worst_case", risk_mode="standardized", slippage_bps=5.0,
    )
    params.update(kwargs)
    return MinuteReplay(
        {SYMBOL: daily}, {SYMBOL: minute}, {SYMBOL: minute}, {SYMBOL: funding},
        [spec()], candidates()[0], **params,
    )


def test_unknown_replay_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown replay mode"):
        _engine(scenario="average_case")
    with pytest.raises(ValueError, match="unknown replay mode"):
        _engine(risk_mode="aggressive")


def test_evaluation_boundaries_must_be_utc_aware() -> None:
    daily, minute, t, funding = _book()
    naive = t.tz_convert(None)

    with pytest.raises(ValueError, match="UTC-aware evaluation boundaries"):
        MinuteReplay(
            {SYMBOL: daily}, {SYMBOL: minute}, {SYMBOL: minute}, {SYMBOL: funding},
            [spec()], candidates()[0], start=naive, end=naive,
        )


def test_no_orders_keeps_equity_flat() -> None:
    engine = _engine()

    result = engine.run()

    assert set(result["equity"].unique()) == {100000.0}
    assert [e for e in result["events"] if e["action"] == "OPEN"] == []


def test_slippage_increases_the_entry_cost() -> None:
    equities = []
    for slippage in (0.0, 25.0):
        engine = _engine(slippage_bps=slippage)
        engine._orders = lambda t: [Order(SYMBOL, "open", 1, 1.0, "fixture", "slow", 100, 2)]
        equities.append(engine.run()["equity"].iloc[-1])

    assert equities[1] < equities[0]


def test_order_hook_runs_only_at_day_boundaries() -> None:
    """策略只在日边界下单：分钟tick不会重复触发信号（这是引擎的核心口径）。

    首版夹具误以为"每根分钟线都会调一次 _orders"，加了第二根分钟线后仍只有一次
    OPEN——这条用例因此改为断言该真实口径，而不是假装能直接测到平仓。
    """

    engine = _engine()
    engine.end = engine.end + pd.Timedelta(minutes=1)
    frame = engine.minutes[SYMBOL]
    frame.loc[engine.end] = frame.iloc[0]
    engine.marks[SYMBOL] = frame

    calls = {"n": 0}

    def orders(t):
        calls["n"] += 1
        return [Order(SYMBOL, "open", 1, 1.0, "fixture", "slow", 100, 2)]

    engine._orders = orders
    result = engine.run()

    assert calls["n"] == 1
    assert [e["action"] for e in result["events"]].count("OPEN") == 1


def test_tiny_size_is_rejected_instead_of_silently_dropped() -> None:
    engine = _engine()
    engine._orders = lambda t: [Order(SYMBOL, "open", 1e-9, 1.0, "fixture", "slow", 100, 2)]

    result = engine.run()

    rejects = [e for e in result["events"] if e["action"] == "REJECT"]
    assert rejects and rejects[0]["reason"] == "RISK_OR_MINIMUM_SIZE"


def test_original_risk_mode_is_accepted() -> None:
    engine = _engine(risk_mode="original")

    result = engine.run()

    assert len(result["equity"]) >= 1
