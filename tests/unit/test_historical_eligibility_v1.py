"""perpetual_audit/历史资格：历史执行上下文的门禁（不涉及回放引擎）。

只覆盖"能不能进入评估"的前置分支：上下文缺失/重叠、证据不合法、历史为空。
这几条是"不允许用被检验策略自身制造执行就绪"这条纪律的实际落点。
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from inv_trend.application.perpetual_audit.历史资格 import HistoricalEligibility

SYMBOL = "AAA"
DATE = pd.Timestamp("2025-06-02")


def _spec(**overrides) -> SimpleNamespace:
    base = dict(
        instrument=SYMBOL,
        effective_from="2020-01-01",
        effective_to=None,
        contract_value=1.0,
        fee_rate=0.0005,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _context(**overrides) -> dict:
    base = {
        "instrument": SYMBOL,
        "available_at": "2025-05-01",
        "effective_from": "2025-01-01",
        "effective_to": None,
        "source": "broker-statement",
        "backtest_validated": True,
        "execution_ready": True,
    }
    base.update(overrides)
    return base


def _bars(rows: int = 0) -> pd.DataFrame:
    index = pd.date_range("2025-01-01", periods=max(rows, 1), freq="D")
    frame = pd.DataFrame(
        {"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "n": 0.1},
        index=index,
    )
    return frame.iloc[:rows]


def _eligibility(contexts) -> HistoricalEligibility:
    return HistoricalEligibility([_spec()], contexts)


def test_missing_context_is_not_evaluated() -> None:
    result = _eligibility([])(SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
                              order=None, bars=_bars(3), cash=100_000.0, equity_history=[])

    assert result["status"] == "NOT_EVALUATED"
    assert result["evaluated"] is False and result["passed"] is False
    assert result["reason"] == "MISSING_OR_OVERLAPPING_HISTORICAL_EXECUTION_CONTEXT"


def test_overlapping_contexts_are_rejected() -> None:
    result = _eligibility([_context(), _context(source="second")])(
        SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
        order=None, bars=_bars(3), cash=100_000.0, equity_history=[])

    assert result["reason"] == "MISSING_OR_OVERLAPPING_HISTORICAL_EXECUTION_CONTEXT"


def test_context_for_another_instrument_does_not_count() -> None:
    result = _eligibility([_context(instrument="OTHER")])(
        SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
        order=None, bars=_bars(3), cash=100_000.0, equity_history=[])

    assert result["reason"] == "MISSING_OR_OVERLAPPING_HISTORICAL_EXECUTION_CONTEXT"


@pytest.mark.parametrize("override", [{"source": ""}, {"execution_ready": "yes"}, {"backtest_validated": 1}])
def test_invalid_context_evidence_is_rejected(override: dict) -> None:
    result = _eligibility([_context(**override)])(
        SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
        order=None, bars=_bars(3), cash=100_000.0, equity_history=[])

    assert result["reason"] == "INVALID_CONTEXT_EVIDENCE"


def test_empty_history_is_not_evaluated() -> None:
    result = _eligibility([_context()])(
        SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
        order=None, bars=_bars(0), cash=100_000.0, equity_history=[])

    assert result["reason"] == "MISSING_HISTORY"


def test_context_outside_its_effective_window_is_ignored() -> None:
    expired = _context(effective_to="2025-01-31")
    result = _eligibility([expired])(
        SYMBOL, DATE, SimpleNamespace(positions={}), 100_000.0,
        order=None, bars=_bars(3), cash=100_000.0, equity_history=[])

    assert result["reason"] == "MISSING_OR_OVERLAPPING_HISTORICAL_EXECUTION_CONTEXT"
