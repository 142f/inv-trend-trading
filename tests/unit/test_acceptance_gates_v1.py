"""application/多品种验收：验收门禁与窗口纪律的纯函数部分（不跑回测）。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from inv_trend.application.多品种验收 import (
    FROZEN_VALIDATION_CHECKPOINT,
    HOLDOUT_START,
    LOCKED_FLOORS,
    _before_holdout,
    _bounded_frames,
    _checkpoint_ok,
    _eligible,
    _gate,
    _plain,
    assert_research_window,
)

ANNUAL_KEY = "年化净收益率"


def test_research_window_refuses_the_locked_holdout() -> None:
    assert_research_window("2023-01-01", "2024-12-31")

    with pytest.raises(ValueError, match="locked holdout"):
        assert_research_window("2023-01-01", HOLDOUT_START)
    with pytest.raises(ValueError, match="locked holdout"):
        assert_research_window(HOLDOUT_START, "2025-06-01")


def test_research_window_localises_naive_timestamps() -> None:
    assert_research_window(pd.Timestamp("2023-01-01"), pd.Timestamp("2024-01-01"))


def _frames() -> dict[str, pd.DataFrame]:
    index = pd.date_range("2023-01-01", periods=40, freq="D", tz="UTC")
    frame = pd.DataFrame({"close": np.arange(40.0)}, index=index)
    return {"AAA": frame}


def test_before_holdout_slices_and_detects_leakage() -> None:
    sliced = _before_holdout(_frames())
    assert sliced["AAA"].index.max() < HOLDOUT_START

    leaked = {"AAA": pd.DataFrame({"close": [1.0]}, index=[pd.Timestamp(HOLDOUT_START)])}
    with pytest.raises(ValueError, match="pre-holdout slice is empty or leaked"):
        _before_holdout(leaked)

    with pytest.raises(ValueError, match="empty or leaked"):
        _before_holdout({"AAA": _frames()["AAA"].iloc[:0]})


def test_bounded_frames_cuts_at_the_end_and_rejects_empty_windows() -> None:
    frames = _frames()
    bounded = _bounded_frames(frames, pd.Timestamp("2023-01-10", tz="UTC"))
    assert bounded["AAA"].index.max() <= pd.Timestamp("2023-01-10", tz="UTC")
    assert len(_bounded_frames(frames, None)["AAA"]) == 40

    with pytest.raises(ValueError, match="no bars in the requested window"):
        _bounded_frames(frames, pd.Timestamp("2022-01-01", tz="UTC"))


def _metrics(**overrides) -> dict:
    base = {
        "net_profit": 1000.0,
        "trade_count": 10,
        "max_drawdown": -0.1,
        "sharpe": 1.0,
        "calmar": 1.0,
        "profit_factor": 1.5,
        ANNUAL_KEY: 0.2,
        "commission": 1.0,
        "spread": 1.0,
        "slippage": 1.0,
        "funding": 1.0,
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    "override",
    [{"net_profit": -1.0}, {"trade_count": 4}, {"max_drawdown": None},
     {"max_drawdown": -0.5}, {"sharpe": None}, {"sharpe": float("nan")}],
)
def test_eligible_rejects_each_violation(override: dict) -> None:
    assert _eligible(_metrics()) is True
    assert _eligible(_metrics(**override)) is False


@pytest.mark.parametrize(
    "override",
    [
        {ANNUAL_KEY: LOCKED_FLOORS["annualized_net_return"] - 0.01},
        {"net_profit": 0.0},
        {"max_drawdown": -(LOCKED_FLOORS["max_drawdown"] + 0.05)},
        {"sharpe": LOCKED_FLOORS["sharpe"] - 0.1},
        {"calmar": LOCKED_FLOORS["calmar"] - 0.1},
        {"profit_factor": LOCKED_FLOORS["profit_factor"] - 0.1},
        {"funding": 0.0},
    ],
)
def test_gate_reports_the_failing_floor(override: dict) -> None:
    assert _gate(_metrics())["passed"] is True

    result = _gate(_metrics(**override))
    assert result["passed"] is False
    assert any(value is False for value in result["checks"].values())


def test_checkpoint_requires_an_exact_reproduction() -> None:
    checkpoint = FROZEN_VALIDATION_CHECKPOINT
    matching = _metrics(
        sharpe=checkpoint["sharpe"],
        net_profit=checkpoint["net_profit"],
        max_drawdown=checkpoint["max_drawdown"],
        trade_count=checkpoint["trade_count"],
    )

    assert _checkpoint_ok(matching) is True
    assert _checkpoint_ok({**matching, "trade_count": checkpoint["trade_count"] + 1}) is False
    assert _checkpoint_ok({**matching, "sharpe": float("nan")}) is False
    assert _checkpoint_ok({**matching, "max_drawdown": None}) is False


def test_plain_normalises_numpy_and_non_finite_values() -> None:
    payload = {
        "ts": pd.Timestamp("2024-01-01", tz="UTC"),
        "f": np.float64(1.5),
        "nan": np.float64("nan"),
        "i": np.int64(3),
        "b": np.bool_(True),
        "nested": [np.float64(2.0), {"k": np.int64(1)}],
    }

    result = _plain(payload)

    assert result["ts"] == "2024-01-01T00:00:00+00:00"
    assert result["f"] == 1.5 and result["nan"] is None
    assert result["i"] == 3 and result["b"] is True
    assert result["nested"][0] == 2.0 and result["nested"][1]["k"] == 1
    assert math.isfinite(result["f"])
