from __future__ import annotations

import pytest

from inv_trend.application.daily_models import DataUpdateResult, StrategyScreeningResult
from inv_trend.application.daily.decision_rules import (
    VERDICT_EXECUTE,
    VERDICT_HALF_SIZE,
    VERDICT_STAND_ASIDE,
    VERDICT_WAIT_CONFIRMATION,
    VERDICT_WAIT_EVIDENCE,
    JudgementThresholds,
    build_judgement_policy,
    summarize_judgement,
)
from inv_trend.application.daily_stages import TrendDecisionService


def _checks(
    *,
    direction: str = "long",
    adx_confirmed: bool = True,
    volume_confirmed: bool = True,
    volume_status: str = "ready",
    relative_volume: float = 1.9,
    volatility_state: str = "normal",
    percentile: float = 0.5,
) -> dict[str, dict[str, object]]:
    return {
        "sma_alignment": {"direction": direction},
        "ema_trend": {"direction": direction},
        "macd_summary": {"direction": direction},
        "trend_quality": {"direction": direction, "confirmed": adx_confirmed},
        "volatility": {"state": volatility_state, "percentile": percentile},
        "volume": {
            "status": volume_status,
            "confirmed": volume_confirmed,
            "relative_volume": relative_volume,
        },
    }


def _snapshot(
    *,
    decision: str = "LONG",
    execution_state: str = "ENTER_LONG",
    reason_code: str = "ENTRY_CONFIRMED",
    score: float = 7.0,
    strength: float | None = 80.0,
    families: int = 4,
    **check_overrides: object,
) -> dict[str, object]:
    return {
        "decision": decision,
        "execution_state": execution_state,
        "trend_direction": "LONG" if decision == "LONG" else "NEUTRAL",
        "reason_code": reason_code,
        "grade": "A" if decision == "LONG" else "NONE",
        "rating": {
            "grade": "A",
            "score": score,
            "aligned_families": ["turtle", "sma", "ema", "macd"][:families],
        },
        "confidence": {"rating_score": score, "evidence_strength": strength},
        "strategy_checks": _checks(**check_overrides),
    }


def _summary(snapshot: dict[str, object], *, enforce: bool = False) -> dict[str, object] | None:
    policy = build_judgement_policy(enforce=enforce)
    return summarize_judgement(policy.evaluate(snapshot))


def test_registry_declares_every_judgement_rule_in_priority_order() -> None:
    assert build_judgement_policy().rule_ids == (
        "judgement.evidence_gap",
        "judgement.volatility_sizing",
        "judgement.volume_confirmation",
        "judgement.confluence",
        "judgement.stand_aside",
    )


def test_thresholds_reject_inverted_or_out_of_range_values() -> None:
    with pytest.raises(ValueError, match="min_evidence_strength"):
        JudgementThresholds(min_evidence_strength=90.0, strong_evidence_strength=60.0)
    with pytest.raises(ValueError, match="min_aligned_families"):
        JudgementThresholds(min_aligned_families=5)
    with pytest.raises(ValueError, match="atr_high_percentile"):
        JudgementThresholds(atr_high_percentile=1.5)


def test_strong_confluence_is_judged_executable() -> None:
    summary = _summary(_snapshot(strength=82.0))
    assert summary is not None
    assert summary["verdict"] == VERDICT_EXECUTE
    assert summary["decided_by"] == "judgement.confluence"
    assert "执行" in str(summary["recommendation"])


def test_confluence_without_projected_strength_still_judges_on_structure() -> None:
    summary = _summary(_snapshot(strength=None))
    assert summary is not None
    assert summary["verdict"] == VERDICT_EXECUTE
    assert summary["confidence"] == 0.5


def test_missing_family_is_a_judged_evidence_gap() -> None:
    summary = _summary(_snapshot(strength=82.0, families=2))
    assert summary is not None
    assert summary["verdict"] == VERDICT_WAIT_EVIDENCE
    assert summary["decided_by"] == "judgement.evidence_gap"


def test_no_executable_trend_is_judged_stand_aside() -> None:

    summary = _summary(
        _snapshot(
            decision="NEUTRAL",
            execution_state="NOT_APPLICABLE",
            reason_code="NO_EXECUTABLE_TREND",
        )
    )
    assert summary is not None
    assert summary["verdict"] == VERDICT_STAND_ASIDE


def test_low_rating_score_is_judged_as_evidence_gap() -> None:
    summary = _summary(_snapshot(score=4.5))
    assert summary is not None
    assert summary["verdict"] == VERDICT_WAIT_EVIDENCE
    assert summary["decided_by"] == "judgement.evidence_gap"
    assert "评级评分" in str(summary["rationale"])


def test_gap_takes_precedence_over_half_size() -> None:
    summary = _summary(
        _snapshot(score=4.5, strength=30.0, volatility_state="high", percentile=0.97)
    )
    assert summary is not None
    assert summary["verdict"] == VERDICT_WAIT_EVIDENCE
    assert summary["rules"] == ["judgement.evidence_gap", "judgement.volatility_sizing"]
    assert summary["details"][1]["verdict"] == VERDICT_HALF_SIZE


def test_extreme_volatility_recommends_half_size() -> None:
    summary = _summary(_snapshot(strength=82.0, volatility_state="high", percentile=0.97))
    assert summary is not None
    assert summary["verdict"] == VERDICT_HALF_SIZE
    assert "50%" in str(summary["recommendation"])


def test_unconfirmed_volume_waits_for_confirmation() -> None:
    summary = _summary(_snapshot(strength=82.0, volume_confirmed=False, relative_volume=1.1))
    assert summary is not None
    assert summary["verdict"] == VERDICT_WAIT_CONFIRMATION
    assert summary["decided_by"] == "judgement.volume_confirmation"


def test_enforcement_is_opt_in_and_only_then_changes_the_action() -> None:
    snapshot = _snapshot(score=4.5)
    advisory = build_judgement_policy()
    enforced = build_judgement_policy(enforce=True)

    assert all(hit.action is None for hit in advisory.evaluate(snapshot))
    assert advisory.first_action(snapshot) is None
    assert enforced.first_action(snapshot).action == "WAIT"
    assert enforced.first_action(snapshot).rule_id == "judgement.evidence_gap"


def _data() -> DataUpdateResult:
    return DataUpdateResult(
        symbol="BTC",
        instrument_id="BTCUSDT.BINANCE.SPOT",
        timeframe="D1",
        update_status="unchanged",
        dataset_version="dataset-v1",
        latest_complete_d1="2026-08-20T00:00:00+00:00",
        quality={"statuses": ["CURATED"], "passed": True},
        freshness={"status": "FRESH"},
        lineage={"verified": True, "curated_sha256": "abc"},
        data_readiness="READY",
    )


def _screen(data: DataUpdateResult, *, score: float = 7.0) -> StrategyScreeningResult:
    return StrategyScreeningResult(
        symbol=data.symbol,
        instrument_id=data.instrument_id,
        timeframe="D1",
        input_data_hash=data.result_hash,
        configuration_hash="config-v1",
        dataset_version=data.dataset_version,
        as_of=data.latest_complete_d1,
        strategy_checks={
            **_checks(),
            "rating": {
                "grade": "A",
                "direction": "long",
                "score": score,
                "family_votes": {
                    "turtle": "long",
                    "sma": "long",
                    "ema": "long",
                    "macd": "long",
                },
                "aligned_families": ["turtle", "sma", "ema", "macd"],
                "quality_adjustments": [],
            },
        },
        turtle_breakouts=({"candidate_id": "turtle-event", "direction": "long", "period": 20},),
        eligibility={"status": "PASSED", "evaluated": True, "passed": True, "results": []},
        screening_status="READY",
    )


def test_service_keeps_the_executable_decision_and_adds_a_judgement() -> None:
    data = _data()
    service = TrendDecisionService(policy=build_judgement_policy())

    result = service.decide(data, _screen(data))

    assert (result.decision, result.execution_state) == ("LONG", "ENTER_LONG")
    assert result.confidence["judgement"]["verdict"] == VERDICT_EXECUTE
    assert "判断：EXECUTE" in result.conclusion
    assert "建议：" in result.conclusion
    assert [hit["rule_id"] for hit in result.policy_hits] == ["judgement.confluence"]


def test_service_reports_an_advisory_gap_without_blocking_the_entry() -> None:
    data = _data()
    service = TrendDecisionService(policy=build_judgement_policy())

    result = service.decide(data, _screen(data, score=4.5))

    assert (result.decision, result.execution_state) == ("LONG", "ENTER_LONG")
    assert result.reason_code == "ENTRY_CONFIRMED"
    assert result.confidence["judgement"]["verdict"] == VERDICT_WAIT_EVIDENCE


def test_service_downgrades_when_enforcement_is_explicitly_enabled() -> None:
    data = _data()
    service = TrendDecisionService(policy=build_judgement_policy(enforce=True))

    result = service.decide(data, _screen(data, score=4.5))

    assert (result.decision, result.execution_state) == ("WAIT", "WAIT")
    assert result.reason_code == "POLICY_judgement.evidence_gap"
    assert result.conclusion.endswith("再评估入场。")


def test_service_leaves_a_foreign_policy_hit_unsummarised() -> None:
    class _Advisory:
        rule_id = "foreign.note"
        priority = 0

        def evaluate(self, snapshot):
            from inv_trend.core.rules import DecisionRuleHit

            return DecisionRuleHit(rule_id=self.rule_id, rationale="仅记录", confidence=0.4)

    data = _data()
    service = TrendDecisionService(policy=build_judgement_policy())
    service.policy.register(_Advisory())

    result = service.decide(data, _screen(data))

    assert [hit["rule_id"] for hit in result.policy_hits] == [
        "judgement.confluence",
        "foreign.note",
    ]
    assert result.confidence["judgement"]["decided_by"] == "judgement.confluence"
    assert "foreign.note" not in result.confidence["judgement"]["rules"]
