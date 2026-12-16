from __future__ import annotations

import pytest

from inv_trend.application.daily.trend_decision import TrendDecisionService
from inv_trend.application.daily_models import DataUpdateResult, StrategyScreeningResult
from inv_trend.application.strategy_config import TrendDecisionConfig

AS_OF = "2026-08-22T00:00:00+00:00"


def _data() -> DataUpdateResult:
    return DataUpdateResult(
        symbol="BTC",
        instrument_id="BTC",
        timeframe="D1",
        update_status="unchanged",
        dataset_version="dataset-v1",
        latest_complete_d1=AS_OF,
        data_readiness="READY",
    )


def _screening(data: DataUpdateResult) -> StrategyScreeningResult:
    return StrategyScreeningResult(
        symbol="BTC",
        instrument_id="BTC",
        timeframe="D1",
        input_data_hash=data.result_hash,
        configuration_hash="configuration-hash",
        dataset_version="dataset-v1",
        as_of=AS_OF,
        strategy_checks={
            "rating": {
                "grade": "A",
                "direction": "long",
                "score": 6.0,
                "family_votes": {"sma": "long", "ema": "long", "macd": "long"},
            }
        },
        turtle_breakouts=(
            {"candidate_id": "turtle-20-long", "period": 20, "direction": "long"},
        ),
        eligibility={
            "status": "PASSED",
            "evaluated": True,
            "passed": True,
            "results": [{"direction": "long", "trade_eligible": True}],
        },
        screening_status="READY",
        commit_evidence={
            "positions": [],
            "replay_analyses": {},
            "base_breakout_assessments": {},
            "report_bundle_seed": {"summary": {}, "series": []},
            "latest_time": AS_OF,
            "session_anchor": AS_OF,
            "cursor_before": "2026-08-21T00:00:00+00:00",
        },
        commit_evidence_hash="commit-evidence-hash",
    )


def test_formal_mode_requires_the_eligibility_gate() -> None:
    with pytest.raises(ValueError):
        TrendDecisionConfig(mode="formal", eligibility_gate_enabled=False)
    assert TrendDecisionConfig(mode="formal", eligibility_gate_enabled=True).mode == "formal"


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError):
        TrendDecisionConfig(mode="live-ish")


def test_mapping_round_trip_accepts_mode() -> None:
    config = TrendDecisionConfig.from_mapping({"mode": "research"})
    assert config.mode == "research"
    with pytest.raises(ValueError):
        TrendDecisionConfig.from_mapping({"mode": "research", "unexpected": 1})


def test_research_mode_never_emits_an_entry_signal() -> None:
    data = _data()
    service = TrendDecisionService(
        TrendDecisionConfig(mode="research", eligibility_gate_enabled=True)
    )
    result = service.decide(data, _screening(data))
    assert result.execution_state == "ENTRY_CANDIDATE_LONG"
    assert result.reason_code == "RESEARCH_MODE_CANDIDATE"


def test_legacy_mode_keeps_the_confirmed_entry() -> None:
    data = _data()
    service = TrendDecisionService(
        TrendDecisionConfig(eligibility_gate_enabled=True)
    )
    result = service.decide(data, _screening(data))
    assert result.execution_state == "ENTER_LONG"
    assert result.reason_code == "ENTRY_CONFIRMED"
