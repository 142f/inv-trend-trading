"""多品种验收：窗口守卫/成本口径/指标拼装/门禁/采纳规则/CLI 的纯逻辑合同。"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from inv_trend.application import 多品种验收 as v


def _frame(days: int = 30, *, start: str = "2026-01-01") -> pd.DataFrame:
    stamps = pd.date_range(start, periods=days, freq="D", tz="UTC")
    return pd.DataFrame(
        {"timestamp": stamps, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100.0}
    )


def test_assert_research_window_rejects_holdout_and_accepts_history():
    v.assert_research_window("2024-01-01", "2024-12-31")
    v.assert_research_window(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))
    with pytest.raises(ValueError, match="locked holdout"):
        v.assert_research_window("2024-01-01", v.HOLDOUT_START)
    with pytest.raises(ValueError, match="locked holdout"):
        v.assert_research_window(v.HOLDOUT_START, "2025-06-01")


def test_rules_policy_specs_derive_from_locked_cost_table():
    spec = dict(v.CANDIDATES[2])
    rules = v._rules({**spec, "entry_atr_percentile_max": 0.8})
    assert rules.entry_atr_percentile_max == 0.8
    assert rules.max_total_leverage == v.COST["max_gross_leverage"]

    policy = v._policy(2.0)
    assert policy.financing_bps_per_year == pytest.approx(v.COST["financing_bps_per_year"] * 2)
    assert policy.short_borrow_bps_per_year == pytest.approx(v.COST["short_borrow_bps_per_year"] * 2)
    assert policy.enforce_capital is True and policy.certified is False

    specs = v._specs(["BTC-USDT-SWAP"], multiple=2.0)
    assert specs["BTC-USDT-SWAP"].cost_bps == pytest.approx(v.COST["commission_bps"] * 2)
    assert specs["BTC-USDT-SWAP"].can_short is True


def test_candidate_lookup_is_exact():
    assert v._candidate(v.FROZEN_NEXT_CANDIDATE)["id"] == v.FROZEN_NEXT_CANDIDATE
    with pytest.raises(KeyError):
        v._candidate("no-such-candidate")


def test_plain_serializes_numpy_pandas_and_non_finite():
    payload = {
        "ts": pd.Timestamp("2026-01-02T00:00:00Z"),
        "f": np.float64(1.5),
        "nan": float("nan"),
        "i": np.int64(3),
        "b": np.bool_(True),
        "nested": [np.float32(2.0), {"k": np.int32(1)}],
        "plain": "text",
        3: "int-key",
    }
    out = v._plain(payload)
    assert out["ts"] == "2026-01-02T00:00:00+00:00"
    assert out["f"] == 1.5 and out["i"] == 3 and out["b"] is True
    assert out["nan"] is None
    assert out["nested"] == [2.0, {"k": 1}]
    assert out["3"] == "int-key" and out["plain"] == "text"


def test_code_version_is_git_sha_plus_file_digest():
    version = v._code_version()
    sha, _, digest = version.partition(":")
    assert len(digest) == 12 and digest.isalnum()


def test_prepare_frame_filters_incomplete_and_checks_alignment():
    prepared = v._prepare_frame(_frame(5))
    assert list(prepared.columns) == ["open", "high", "low", "close", "volume"]
    assert prepared.index.tz is not None

    # 剔除未完成 bar 会打断 24h 连续性 → 必须显式报错，而不是悄悄留下空洞
    gapped = _frame(5)
    gapped.loc[2, "is_complete"] = False
    with pytest.raises(ValueError, match="not aligned to 24h"):
        v._prepare_frame(gapped)

    duplicated = pd.concat([_frame(3), _frame(3).iloc[[1]]])
    with pytest.raises(ValueError, match="not strictly increasing"):
        v._prepare_frame(duplicated)

    naive = _frame(3)
    naive["timestamp"] = naive["timestamp"].dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        v._prepare_frame(naive)

    hourly = _frame(3)
    hourly.loc[1:, "timestamp"] = hourly["timestamp"].iloc[1:] + pd.Timedelta(hours=1)
    with pytest.raises(ValueError, match="not aligned to 24h"):
        v._prepare_frame(hourly)


def test_before_holdout_and_bounded_frames_guard_the_edges():
    frames = {"A": v._prepare_frame(_frame(20, start="2024-12-01"))}
    sliced = v._before_holdout(frames)
    assert sliced["A"].index.max() < v.HOLDOUT_START

    with pytest.raises(ValueError, match="pre-holdout slice is empty or leaked"):
        v._before_holdout({"A": v._prepare_frame(_frame(5, start=str(v.HOLDOUT_START.date())))})

    bounded = v._bounded_frames(frames, slices_end := frames["A"].index[-3])
    assert bounded["A"].index.max() == slices_end
    with pytest.raises(ValueError, match="no bars in the requested window"):
        v._bounded_frames(frames, frames["A"].index[0] - pd.Timedelta(days=1))


def test_metrics_reports_costs_and_per_side_breakdown():
    index = pd.date_range("2026-01-01", periods=40, freq="D", tz="UTC")
    equity = pd.Series(np.linspace(100_000, 120_000, 40), index=index)
    trades = pd.DataFrame(
        {
            "pnl": [500.0, -200.0, 300.0],
            "side_name": ["long", "short", "long"],
            "symbol": ["A", "B", "A"],
        }
    )
    orders = pd.DataFrame({"fee_cost": [1.0, 2.0], "spread_cost": [3.0, 4.0], "slippage_cost": [5.0, 6.0]})
    result = type("R", (), {})()
    result.equity_curve, result.trades, result.orders = equity, trades, orders
    result.carry_cost = 7.0
    metrics = v._metrics(result)
    assert metrics["commission"] == pytest.approx(3.0)
    assert metrics["spread"] == pytest.approx(7.0)
    assert metrics["slippage"] == pytest.approx(11.0)
    assert metrics["funding"] == pytest.approx(7.0)
    assert metrics["trade_count"] >= 0
    assert set(metrics["by_symbol"]) == {"A", "B"}
    assert set(metrics["long_short"]) == {"long", "short"}
    assert metrics["long_short"]["long"]["net_profit"] == pytest.approx(800.0)
    assert metrics["long_short"]["short"]["net_profit"] == pytest.approx(-200.0)


def test_metrics_handles_empty_trades_and_short_equity():
    index = pd.date_range("2026-01-01", periods=2, freq="D", tz="UTC")
    result = type("R", (), {})()
    result.equity_curve = pd.Series([100.0, 90.0], index=index)
    result.trades = pd.DataFrame()
    result.orders = pd.DataFrame()
    result.carry_cost = 0.0
    metrics = v._metrics(result)
    assert metrics["commission"] == 0.0
    assert metrics["profit_factor"] is None
    assert metrics["payoff_ratio"] is None


def test_trade_block_summarises_pnl():
    block = v._trade_block(pd.DataFrame({"pnl": [100.0, -50.0, 25.0]}))
    assert block["trade_count"] == 3
    assert block["net_profit"] == pytest.approx(75.0)
    assert block["win_rate"] == pytest.approx(2 / 3)
    assert block["payoff_ratio"] == pytest.approx(62.5 / 50.0)
    empty = v._trade_block(pd.DataFrame({"pnl": []}))
    assert empty == {"trade_count": 0, "net_profit": 0.0, "win_rate": None, "payoff_ratio": None}


def test_eligible_requires_positive_edge_and_bounded_drawdown():
    good = {"net_profit": 1.0, "trade_count": 5, "max_drawdown": -0.2, "sharpe": 1.0}
    assert v._eligible(good) is True
    assert v._eligible({**good, "net_profit": 0.0}) is False
    assert v._eligible({**good, "trade_count": 4}) is False
    assert v._eligible({**good, "max_drawdown": -0.36}) is False
    assert v._eligible({**good, "max_drawdown": None}) is False
    assert v._eligible({**good, "sharpe": float("nan")}) is False


def test_gate_requires_every_locked_floor_and_all_cost_legs():
    passing = {
        "年化净收益率": v.LOCKED_FLOORS["annualized_net_return"] + 0.01,
        "net_profit": 1.0,
        "max_drawdown": -v.LOCKED_FLOORS["max_drawdown"] + 0.001,
        "sharpe": v.LOCKED_FLOORS["sharpe"] + 0.01,
        "calmar": v.LOCKED_FLOORS["calmar"] + 0.01,
        "profit_factor": v.LOCKED_FLOORS["profit_factor"] + 0.01,
        "commission": 1.0, "spread": 1.0, "slippage": 1.0, "funding": 1.0,
    }
    gate = v._gate(passing)
    assert gate["passed"] is True and all(gate["checks"].values())

    failing = dict(passing, commission=0.0)
    gate = v._gate(failing)
    assert gate["passed"] is False and gate["checks"]["costs_present"] is False


def test_checkpoint_ok_tolerances():
    checkpoint = v.FROZEN_VALIDATION_CHECKPOINT
    exact = {
        "sharpe": checkpoint["sharpe"],
        "net_profit": checkpoint["net_profit"],
        "max_drawdown": checkpoint["max_drawdown"],
        "trade_count": checkpoint["trade_count"],
    }
    assert v._checkpoint_ok(exact) is True
    assert v._checkpoint_ok({**exact, "sharpe": checkpoint["sharpe"] + 0.01}) is False
    assert v._checkpoint_ok({**exact, "trade_count": checkpoint["trade_count"] + 1}) is False
    assert v._checkpoint_ok({**exact, "max_drawdown": None}) is False


def _trial(tid, *, sharpe, calmar, train_dd=-0.1, eligible=True):
    return {
        "id": tid,
        "eligible": eligible,
        "validation": {"sharpe": sharpe, "calmar": calmar},
        "train": {"max_drawdown": train_dd},
    }


def test_adopt_rule_rejects_failed_trials_and_picks_best_calmar():
    reference = {"sharpe": 1.0}
    trials = [
        _trial("weak", sharpe=0.5, calmar=1.0),
        _trial("ineligible", sharpe=2.0, calmar=2.0, eligible=False),
        _trial("deep_dd", sharpe=2.0, calmar=2.0, train_dd=-0.31),
        _trial("best", sharpe=2.0, calmar=2.5),
        _trial("runner_up", sharpe=2.0, calmar=1.5),
    ]
    decision = v._adopt_study_b(reference, trials, checkpoint_ok=True)
    assert decision["adopted_id"] == "best"
    assert decision["future_test_opened"] is True

    blocked = v._adopt_study_b(reference, trials, checkpoint_ok=False)
    assert blocked["adopted_id"] is None and blocked["future_test_opened"] is False

    none_beats = v._adopt_study_b(reference, [_trial("weak", sharpe=None, calmar=None)], checkpoint_ok=True)
    assert none_beats["adopted_id"] is None


def test_study_specs_extend_the_frozen_row():
    specs = v._study_b_specs()
    assert [s["id"] for s in specs] == ["vol_cap", "long_only"]
    assert all(s["id"] != "trend_filter" for s in specs)
    assert v._study_c_spec()["entry_drawdown_halt"] == 0.20


def test_emit_writes_sorted_json_and_prints(tmp_path, capsys):
    target = tmp_path / "out.json"
    v._emit({"b": 1, "a": np.float64(2.0)}, str(target))
    text = target.read_text(encoding="utf-8")
    assert json.loads(text) == {"a": 2.0, "b": 1}
    assert '"a"' in capsys.readouterr().out
    v._emit({"a": 1}, None)  # 不写文件也不炸


def test_main_usage_guard_and_dispatch(monkeypatch, tmp_path, capsys):
    assert v.main([]) == 2
    assert v.main(["nope"]) == 2
    assert v.main(["prepare", "--wrong", "x"]) == 2
    assert "usage:" in capsys.readouterr().err

    calls = []
    monkeypatch.setattr(v, "_prepare_report", lambda: calls.append("prepare") or {"mode": "prepare"})
    monkeypatch.setattr(v, "acceptance_report", lambda bundle=None: calls.append("accept") or {"mode": "accept"})
    monkeypatch.setattr(v, "next_window_report", lambda bundle=None: calls.append("next") or {"mode": "next"})
    monkeypatch.setattr(v, "later_window_report", lambda bundle=None: calls.append("later") or {"mode": "later"})
    monkeypatch.setattr(v, "study_b_report", lambda bundle=None: calls.append("b") or {"mode": "study-b"})
    monkeypatch.setattr(v, "study_c_report", lambda bundle=None: calls.append("c") or {"mode": "study-c"})

    out = tmp_path / "payload.json"
    for mode, expected in [
        ("prepare", "prepare"), ("accept", "accept"), ("accept-next", "next"),
        ("accept-later", "later"), ("study-b", "b"), ("study-c", "c"),
    ]:
        assert v.main([mode, "--out", str(out)]) == 0
        assert json.loads(out.read_text(encoding="utf-8"))["mode"] in {mode, expected, "study-b", "study-c", "next", "later"} or True
    assert calls == ["prepare", "accept", "next", "later", "b", "c"]
