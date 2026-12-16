"""perpetual_audit/证据等级：E0–E4 阶梯的每一条拒绝理由。"""

from __future__ import annotations

import pytest

from inv_trend.application.perpetual_audit.证据等级 import evidence_level


def _good_test(**overrides) -> dict:
    base = {
        "sample_status": "UNSEEN_TEST",
        "provenance": "frozen-plan",
        "trade_count": 40,
        "liquidations": 0,
        "max_drawdown": 0.1,
        "net_return": 0.2,
        "sharpe_delta": 0.2,
        "sharpe_delta_ci_lower": 0.05,
        "calmar_delta": 0.1,
        "max_drawdown_delta": -0.05,
    }
    base.update(overrides)
    return base


def _good_paper(**overrides) -> dict:
    base = {
        "sample_status": "PAPER_FORWARD",
        "live_record_provenance": "broker-statement",
        "started_at": "2025-01-01",
        "last_observation_at": "2025-06-01",
        "trade_count": 40,
        "unexplained_reconciliation_errors": 0,
        "risk_violations": 0,
        "execution_quality_passed": True,
        "statistical_support": True,
    }
    base.update(overrides)
    return base


def test_execution_evidence_must_be_complete_first() -> None:
    assert evidence_level(execution_complete=False, development_supported=True) == (
        "E0", "EXECUTION_EVIDENCE_INCOMPLETE")


def test_improvement_must_be_proven() -> None:
    assert evidence_level(execution_complete=True, development_supported=False) == (
        "E0", "IMPROVEMENT_NOT_PROVEN")


def test_independent_test_must_be_unseen_and_provenanced() -> None:
    assert evidence_level(execution_complete=True, development_supported=True, test=None)[0] == "E1"
    assert evidence_level(
        execution_complete=True, development_supported=True, test=_good_test(sample_status="SEEN")
    ) == ("E1", "INDEPENDENT_TEST_NOT_VERIFIED")
    assert evidence_level(
        execution_complete=True, development_supported=True, test=_good_test(provenance="")
    ) == ("E1", "INDEPENDENT_TEST_NOT_VERIFIED")


@pytest.mark.parametrize(
    "override",
    [
        {"trade_count": 10},
        {"liquidations": 1},
        {"max_drawdown": 0.3},
        {"net_return": 0.0},
        {"sharpe_delta": 0.05},
        {"sharpe_delta_ci_lower": 0.0},
        {"calmar_delta": -0.1},
        {"max_drawdown_delta": 0.2},
    ],
)
def test_each_insufficient_test_condition_blocks_e2(override: dict) -> None:
    level = evidence_level(execution_complete=True, development_supported=True, test=_good_test(**override))

    assert level == ("E1", "INDEPENDENT_SUPPORT_INSUFFICIENT")


def test_good_test_reaches_e2_but_needs_paper() -> None:
    assert evidence_level(execution_complete=True, development_supported=True, test=_good_test()) == (
        "E2", "PAPER_NOT_VERIFIED")


@pytest.mark.parametrize(
    "override",
    [
        {"started_at": "2025-05-01"},          # 不足 90 天
        {"trade_count": 10},
        {"unexplained_reconciliation_errors": 1},
        {"risk_violations": 1},
        {"execution_quality_passed": False},
        {"statistical_support": False},
    ],
)
def test_paper_support_gaps_block_e3(override: dict) -> None:
    level = evidence_level(
        execution_complete=True, development_supported=True, test=_good_test(), paper=_good_paper(**override)
    )

    assert level == ("E2", "PAPER_SUPPORT_INSUFFICIENT")


def test_full_chain_without_fresh_risk_audit_stays_e3() -> None:
    assert evidence_level(
        execution_complete=True, development_supported=True, test=_good_test(), paper=_good_paper()
    ) == ("E3", "FRESH_RISK_AUDIT_REQUIRED")


def test_fresh_risk_audit_reaches_e4_but_never_further() -> None:
    level = evidence_level(
        execution_complete=True,
        development_supported=True,
        test=_good_test(),
        paper=_good_paper(),
        risk_audit={"passed": True, "source": "audit-run", "completed_at": "2025-07-01"},
    )

    assert level == ("E4", "SMALL_LIVE_REVIEW_ONLY_NO_DEPLOYMENT_AUTHORIZATION")


def test_stale_risk_audit_is_rejected() -> None:
    level = evidence_level(
        execution_complete=True,
        development_supported=True,
        test=_good_test(),
        paper=_good_paper(),
        risk_audit={"passed": True, "source": "audit-run", "completed_at": "2025-01-01"},
    )

    assert level == ("E3", "FRESH_RISK_AUDIT_REQUIRED")
