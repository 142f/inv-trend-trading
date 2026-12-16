from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.adapters.execution.paper_router import PaperOrder, PaperRouter


def _router(tmp_path: Path, **kwargs) -> PaperRouter:
    return PaperRouter(tmp_path / "paper" / "state.json", allow_trading=True, **kwargs)


def test_order_fills_with_slippage_and_commission(tmp_path: Path) -> None:
    router = _router(tmp_path, slippage_bps=10, commission_bps=10)
    record = router.submit(PaperOrder("c1", "AAPL", "BUY", 10), price=100.0)
    assert record["status"] == "FILLED"
    assert record["fill_price"] == pytest.approx(100.1)
    assert record["commission"] == pytest.approx(1001.0 * 0.001)
    assert router.positions()["AAPL"] == pytest.approx(10.0)


def test_duplicate_client_order_id_never_double_fills(tmp_path: Path) -> None:
    router = _router(tmp_path)
    first = router.submit(PaperOrder("c1", "AAPL", "BUY", 10), price=100.0)
    again = router.submit(PaperOrder("c1", "AAPL", "BUY", 10), price=120.0)
    assert again["duplicate"] is True
    assert again["fill_price"] == first["fill_price"]
    assert router.positions()["AAPL"] == pytest.approx(10.0)


def test_sell_reduces_the_position(tmp_path: Path) -> None:
    router = _router(tmp_path)
    router.submit(PaperOrder("b", "AAPL", "BUY", 10), price=100.0)
    router.submit(PaperOrder("s", "AAPL", "SELL", 4), price=110.0)
    assert router.positions()["AAPL"] == pytest.approx(6.0)


def test_disabled_router_refuses_orders(tmp_path: Path) -> None:
    router = PaperRouter(tmp_path / "state.json")
    with pytest.raises(PermissionError):
        router.submit(PaperOrder("c1", "AAPL", "BUY", 1), price=100.0)


def test_reconcile_reports_position_drift(tmp_path: Path) -> None:
    router = _router(tmp_path)
    router.submit(PaperOrder("c1", "AAPL", "BUY", 10), price=100.0)
    assert router.reconcile({"AAPL": 10.0})["ok"] is True
    drift = router.reconcile({"AAPL": 8.0})
    assert drift["ok"] is False
    assert drift["diffs"] == [{"symbol": "AAPL", "booked": 10.0, "expected": 8.0}]


def test_state_is_persisted_and_reloadable(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    PaperRouter(path, allow_trading=True).submit(PaperOrder("c1", "MSFT", "BUY", 2), price=50.0)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["orders"]["c1"]["status"] == "FILLED"
    assert PaperRouter(path).positions()["MSFT"] == pytest.approx(2.0)


def test_order_validation() -> None:
    with pytest.raises(ValueError):
        PaperOrder("", "AAPL", "BUY", 1)
    with pytest.raises(ValueError):
        PaperOrder("c", "AAPL", "HOLD", 1)
    with pytest.raises(ValueError):
        PaperOrder("c", "AAPL", "BUY", 0)


def test_intents_only_for_grade_a_with_positive_size() -> None:
    from inv_trend.adapters.execution.paper_router import intents_from_rows

    rows = [
        {"symbol": "AAA", "decision": {"rating": {"grade": "A", "direction": "long"}, "suggested_qty": {"long": 10, "short": 0}}},
        {"symbol": "BBB", "decision": {"rating": {"grade": "B", "direction": "long"}, "suggested_qty": {"long": 5, "short": 0}}},
        {"symbol": "CCC", "decision": {"rating": {"grade": "A", "direction": "long"}, "suggested_qty": {"long": 0, "short": 0}}},
        {"symbol": "DDD"},
    ]
    intents = intents_from_rows(rows, as_of="2026-11-20")
    assert [item["symbol"] for item in intents] == ["AAA"]
    assert intents[0]["client_order_id"] == "2026-11-20:AAA:BUY"
    assert intents[0]["qty"] == 10.0


def test_short_intent_is_a_sell() -> None:
    from inv_trend.adapters.execution.paper_router import intents_from_rows

    rows = [{"symbol": "EEE", "decision": {"rating": {"grade": "A", "direction": "short"}, "suggested_qty": {"long": 0, "short": 7}}}]
    intents = intents_from_rows(rows, as_of="2026-11-20")
    assert intents[0]["side"] == "SELL"
    assert intents[0]["qty"] == 7.0


def test_plan_marks_stale_payload() -> None:
    from datetime import datetime, timezone

    from inv_trend.adapters.execution.paper_router import plan_from_payload

    plan = plan_from_payload(
        {"as_of": "2026-11-10", "rows": []},
        now=datetime(2026, 11, 22, tzinfo=timezone.utc),
        max_age_days=4,
    )
    assert plan["stale"] is True
    assert plan["intents"] == []


def test_plan_lists_intents_for_fresh_payload() -> None:
    from datetime import datetime, timezone

    from inv_trend.adapters.execution.paper_router import plan_from_payload

    plan = plan_from_payload(
        {
            "as_of": "2026-11-20",
            "rows": [{"symbol": "AAA", "decision": {"rating": {"grade": "A", "direction": "long"}, "suggested_qty": {"long": 3}}}],
        },
        now=datetime(2026, 11, 22, tzinfo=timezone.utc),
    )
    assert plan["stale"] is False
    assert plan["intents"][0]["client_order_id"] == "2026-11-20:AAA:BUY"
