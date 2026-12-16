"""滚动验证：前缀裁剪/成本口径/落盘/fold 归集/源码摘要（此前 41.2% 覆盖）。"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from inv_trend.adapters.multi_asset.models.domain import AssetSpec
from inv_trend.application import 滚动验证 as rv


def _frame(days: int = 20, *, start: str = "2026-01-01") -> pd.DataFrame:
    index = pd.date_range(start, periods=days, freq="D", tz="UTC")
    frame = pd.DataFrame(
        {"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100.0}, index=index
    )
    frame.index.name = "date"
    frame["bar_open"] = frame.index
    frame["bar_end"] = frame.index + pd.Timedelta(days=1)
    return frame


def test_prefix_cuts_by_bar_end_and_keeps_warmup_tail():
    data = {"AAA": _frame(20)}
    cutoff = pd.Timestamp("2026-01-11", tz="UTC")
    out = rv.prefix(data, cutoff)
    assert out["AAA"]["bar_end"].max() < cutoff

    windowed = rv.prefix(data, cutoff, start=pd.Timestamp("2026-01-06", tz="UTC"), warmup=3)
    kept = windowed["AAA"]
    # warmup 取 start 之前的最后 3 根，之后全部保留
    assert (kept.index < pd.Timestamp("2026-01-06", tz="UTC")).sum() == 3
    assert kept["bar_end"].max() < cutoff


def test_prefix_refuses_an_empty_prefix():
    with pytest.raises(ValueError, match="没有已完成K线"):
        rv.prefix({"AAA": _frame(3)}, pd.Timestamp("2020-01-01", tz="UTC"))


def _spec_params(**overrides) -> dict:
    """按 AssetSpec 的默认值搭一份合法参数，只覆盖测试关心的字段。"""

    params = {
        name: param.default
        for name, param in inspect.signature(AssetSpec).parameters.items()
        if param.default is not inspect.Parameter.empty and name != "symbol"
    }
    params.setdefault("cluster", "crypto")   # cluster 无默认值，必须显式给
    params.update(overrides)
    return params


def test_specs_for_disallows_shorting_equities_and_scales_costs():
    config = {
        "specs": {
            "AAA": _spec_params(asset_class="equity", cost_bps=5.0, slippage_bps=2.0),
            "XAUUSD": _spec_params(asset_class="metal", cost_bps=5.0, slippage_bps=2.0),
        }
    }
    specs = rv._specs_for({"AAA": _frame(), "XAUUSD": _frame()}, config,
                          {"spec_overrides": {"can_short": True}}, cost_multiple=2.0)
    assert specs["AAA"].can_short is False          # 股票无借券清单 → 禁空
    assert specs["XAUUSD"].can_short is True
    assert specs["AAA"].cost_bps == pytest.approx(10.0)
    assert specs["AAA"].slippage_bps == pytest.approx(4.0)
    assert specs["AAA"].max_symbol_leverage == pytest.approx(0.35)


def test_cash_candidate_disables_both_systems():
    base = {"id": "x", "name": "x", "rules": {"fast_system_enabled": True, "slow_system_enabled": True},
            "take_profit_n": 2.0, "spec_overrides": {"can_short": True}}
    cash = rv._cash_candidate(base)
    assert cash["id"] == "现金"
    assert cash["rules"]["fast_system_enabled"] is False
    assert cash["rules"]["slow_system_enabled"] is False
    assert cash["take_profit_n"] == 0.0 and cash["spec_overrides"] == {}
    assert base["rules"]["fast_system_enabled"] is True   # 不改原对象


def _window(start, end) -> SimpleNamespace:
    start_ts = pd.Timestamp(start, tz="UTC")
    end_ts = pd.Timestamp(end, tz="UTC")
    return SimpleNamespace(
        test_start=start_ts, test_end_exclusive=end_ts,
        as_dict=lambda: {"start": start, "end": end},
    )


def _result(equity: pd.Series) -> SimpleNamespace:
    trades = pd.DataFrame(
        {
            "exit_time": ["2026-01-03T00:00:00Z", "2026-02-03T00:00:00Z"],
            "pnl": [10.0, -5.0],
            "side": [1, -1],
        }
    )
    orders = pd.DataFrame({"time": ["2026-01-03T00:00:00Z", "2026-02-03T00:00:00Z"], "fee_cost": [1.0, 1.0]})
    ledger = pd.DataFrame(
        {
            "time": ["2026-01-02T00:00:00Z", "2026-01-04T00:00:00Z", "2026-02-04T00:00:00Z"],
            "carry_cost_cumulative": [0.0, 2.0, 5.0],
            "open_positions": [0, 1, 1],
        }
    )
    return SimpleNamespace(equity_curve=equity, trades=trades, orders=orders, cash_ledger=ledger)


def test_fold_metrics_slices_each_window_and_carries_cost_delta():
    equity = pd.Series(
        [100000.0, 101000.0, 102000.0, 103000.0],
        index=pd.to_datetime(["2026-01-02", "2026-01-04", "2026-02-04", "2026-02-06"], utc=True),
    )
    result = _result(equity)
    windows = [_window("2026-01-01", "2026-02-01"), _window("2026-02-01", "2026-03-01")]
    rows = rv._fold_metrics(result, windows)
    assert len(rows) == 2
    assert rows[0]["start"] == "2026-01-01" and rows[0]["initial_equity"] == pytest.approx(100000.0)
    assert rows[0]["metrics"]["carry_cost"] == pytest.approx(2.0)   # 第一段 carry 增量
    assert rows[1]["metrics"]["carry_cost"] == pytest.approx(3.0)   # 第二段 carry 增量
    assert rows[0]["metrics"]["long_count"] == 1 and rows[0]["metrics"]["short_count"] == 0


def test_fold_metrics_skips_windows_without_equity():
    equity = pd.Series([100000.0], index=pd.to_datetime(["2026-01-02"], utc=True))
    rows = rv._fold_metrics(_result(equity), [_window("2025-01-01", "2025-02-01")])
    assert rows == []


def test_write_run_falls_back_to_gzip_csvs(tmp_path):
    folder = tmp_path / "run-1"
    equity = pd.Series([100.0, 101.0], index=pd.date_range("2026-01-01", periods=2, freq="D", tz="UTC"))
    result = SimpleNamespace(
        equity_curve=equity,
        trades=pd.DataFrame({"pnl": [1.0]}),
        orders=pd.DataFrame({"fee_cost": [0.5]}),
        trade_details=pd.DataFrame({"qty": [1.0]}),
        cash_ledger=pd.DataFrame({"carry_cost_cumulative": [0.0]}),
        decisions=pd.DataFrame({"step": [1]}),
        attribution=pd.DataFrame({"symbol": ["AAA"]}),
    )
    metadata = rv.write_run(folder, result, {"scope": "TRAIN_ONLY"})
    written = sorted(p.name for p in folder.iterdir())
    assert "运行记录.json" in written
    assert sum(1 for name in written if name.endswith(".csv.gz")) == 7
    assert set(metadata["files_sha256"]) and metadata["scope"] == "TRAIN_ONLY"
    with pytest.raises(FileExistsError):
        rv.write_run(folder, result, {"scope": "TRAIN_ONLY"})  # 不可覆盖既有运行目录


def test_source_digest_is_stable_and_ordered(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("b = 2\n", encoding="utf-8")
    (tmp_path / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
    first = rv._source_digest(tmp_path)
    second = rv._source_digest(tmp_path)
    assert first == second and len(first) == 64
    (tmp_path / "src" / "a.py").write_text("a = 3\n", encoding="utf-8")
    assert rv._source_digest(tmp_path) != first
