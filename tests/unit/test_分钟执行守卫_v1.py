"""分钟执行：构造与运行前的"失败即拒绝"契约（此前 65% 覆盖）。

真实回放需要分钟级日历，但**拒绝路径**不需要 —— 而它们恰恰是执行完整性的底线：
边界必须 UTC-aware、日历必须对齐且连续、资金费事件必须带当时标记价且不能落在分钟以下。
"""

from __future__ import annotations

import pandas as pd
import pytest

from inv_trend.application.perpetual_audit.分钟执行 import MinuteReplay
from inv_trend.application.perpetual_audit.研究协议 import candidates

CANDIDATE = candidates()[0]


def _daily(days: int = 3, symbol: str = "AAA") -> dict[str, pd.DataFrame]:
    index = pd.date_range("2026-01-01", periods=days, freq="D", tz="UTC")
    frame = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 10.0}, index=index
    )
    return {symbol: frame}


def _minute(minutes: int = 5, symbol: str = "AAA", start: str = "2026-01-01 10:00") -> dict[str, pd.DataFrame]:
    index = pd.date_range(start, periods=minutes, freq="min", tz="UTC")
    frame = pd.DataFrame(
        {"open": 100.0, "high": 100.6, "low": 99.5, "close": 100.2, "volume": 1.0}, index=index
    )
    return {symbol: frame}


def _build(**overrides):
    kwargs = dict(
        daily=_daily(),
        minutes=_minute(),
        marks=_minute(),
        funding={},
        specs=[],
        candidate=CANDIDATE,
        start=pd.Timestamp("2026-01-01 10:00", tz="UTC"),
        end=pd.Timestamp("2026-01-01 10:04", tz="UTC"),
    )
    kwargs.update(overrides)
    return MinuteReplay(**kwargs)


def test_rejects_unknown_replay_modes():
    with pytest.raises(ValueError, match="unknown replay mode"):
        _build(scenario="middle_case")
    with pytest.raises(ValueError, match="unknown replay mode"):
        _build(risk_mode="aggressive")


def test_requires_utc_aware_and_ordered_boundaries():
    with pytest.raises(ValueError, match="UTC-aware evaluation boundaries"):
        _build(start=pd.Timestamp("2026-01-01 10:00"))
    with pytest.raises(ValueError, match="UTC-aware evaluation boundaries"):
        _build(end=pd.Timestamp("2026-01-01 09:00", tz="UTC"))


def test_daily_architecture_requires_a_historical_eligibility_provider():
    daily_candidate = dict(CANDIDATE, architecture="daily")
    with pytest.raises(ValueError, match="requires historical eligibility provider"):
        _build(candidate=daily_candidate)


def test_run_rejects_misaligned_minute_calendars():
    replay = _build(marks=_minute(start="2026-01-01 10:01"))
    with pytest.raises(ValueError, match="aligned complete last/mark minute calendars"):
        replay.run()


def test_run_rejects_gap_in_execution_minutes():
    minutes = _minute(minutes=5)
    marks = _minute(minutes=5)
    gap = minutes["AAA"].index[2]
    for table in (minutes, marks):
        table["AAA"] = table["AAA"].drop(gap)   # 两边一起挖掉中间一分钟：对齐但仍不连续
    with pytest.raises(ValueError, match="missing execution minutes"):
        _build(minutes=minutes, marks=marks).run()


def test_run_requires_contemporaneous_mark_price_on_funding_events():
    funding = {"AAA": pd.DataFrame(
        {"funding_rate": 0.0001},
        index=pd.DatetimeIndex([pd.Timestamp("2026-01-01 10:02", tz="UTC")]),
    )}
    with pytest.raises(ValueError, match="requires contemporaneous mark price"):
        _build(funding=funding).run()


def test_run_rejects_subminute_funding_events():
    funding = {"AAA": pd.DataFrame(
        {"funding_rate": 0.0001, "mark_price_at_event": 100.0},
        index=pd.DatetimeIndex([pd.Timestamp("2026-01-01 10:02:30", tz="UTC")]),
    )}
    with pytest.raises(ValueError, match="subminute funding"):
        _build(funding=funding).run()


def _spec(symbol: str = "AAA"):
    from inv_trend.core.永续风控 import InstrumentSpec, PositionTier

    return InstrumentSpec(
        instrument=symbol,
        instrument_spec_version="v1",
        position_tier_version="v1",
        effective_from="2020-01-01T00:00:00+00:00",
        effective_to=None,
        source="test",
        spec_status="SIMULATED_SPEC",
        contract_value=1.0,
        lot_size=1.0,
        minimum_size=1.0,
        exchange_max_leverage=3.0,
        fee_rate=0.0005,
        liquidation_fee_rate=0.005,
        tiers=(PositionTier(notional_cap=1e9, maintenance_rate=0.01, max_leverage=3.0),),
    )


def test_a_flat_minute_window_runs_to_completion_without_trades():
    replay = _build(specs=[_spec()])
    result = replay.run()

    equity = result["equity"]
    assert isinstance(equity, pd.Series)
    # 起点（start 前 1ns）+ 窗口末点
    assert len(equity) >= 2
    assert equity.index[0] < replay.start
    assert equity.iloc[0] == pytest.approx(100000.0)
    assert equity.iloc[-1] == pytest.approx(100000.0)
    # 横盘 5 分钟没有突破信号，也没有资金费：不该产生成交、歧义或事件
    assert result["trades"] == []
    assert result["ambiguities"] == []
    assert result["scenario"] == "worst_case"
    assert result["liquidation_count"] == 0


def test_flat_window_keeps_equity_flat_and_state_empty():
    replay = _build(specs=[_spec()])
    replay.run()
    assert replay.state.positions == {}
    assert replay.cash == pytest.approx(100000.0)
    assert replay.prices["AAA"] == pytest.approx(100.2)   # 末点更新为 mark close
