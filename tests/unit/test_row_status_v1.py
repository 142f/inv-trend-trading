"""Contracts for the four data-driven empty-state kinds."""

from __future__ import annotations

from inv_trend.application.market_panels import allocate_portfolio, apply_market_cap, classify_row_status
from inv_trend.application.market_panels.组合风控 import (
    STATUS_EXECUTABLE,
    STATUS_NO_DATA,
    STATUS_NOT_APPLICABLE,
    STATUS_NOT_TRIGGERED,
    STATUS_RISK_BLOCKED,
)


def _row(symbol, *, grade="A", direction="long", triggered=True, scale=1.0, applicable=True,
         warmup=True, price=100.0, stop=90.0, base_qty=100):
    return {
        "symbol": symbol, "close": price, "warmup_ok": warmup, "adx": 30.0,
        "relative_volume": 1.0, "funds": "QQQ",
        "decision": {
            "rating": {"grade": grade, "direction": direction, "score": 8.0},
            "regime": {"regime": "TREND_FRIENDLY", "applicable": applicable,
                       "confidence": 0.8, "blockers": []},
            "sizing": {"state_scale": scale, "side_scale": {"long": scale, "short": 0.0},
                       "base_qty": {"long": base_qty, "short": base_qty},
                       "adjusted_qty": {"long": int(base_qty * scale), "short": 0}},
            "breakouts": [{"period": 20, "direction": direction, "level": 99.0,
                           "distance_pct": -1.0 if triggered else 3.0, "triggered": triggered}],
            "stops": {"long": stop, "short": 110.0},
            "suggested_qty": {"long": int(base_qty * scale), "short": 0},
        },
    }


def test_four_kinds_are_distinguishable() -> None:
    rows = [
        _row("EXEC"),
        _row("WAIT", triggered=False, grade="C"),
        _row("NOAPP", scale=0.0, applicable=False),
        _row("BAD", warmup=False),
    ]
    plan = allocate_portfolio(rows, equity=100_000.0, risk_pct=0.005, stop_n=2.0)
    kinds = classify_row_status(rows, plan)
    assert kinds["EXEC"] == STATUS_EXECUTABLE
    assert kinds["WAIT"] == STATUS_NOT_TRIGGERED
    assert kinds["NOAPP"] == STATUS_NOT_APPLICABLE
    assert kinds["BAD"] == STATUS_NO_DATA


def test_budget_exhaustion_is_risk_blocked_not_no_data() -> None:
    rows = [_row("A1", price=100.0, stop=99.0), _row("A2", price=100.0, stop=99.0)]
    plan = allocate_portfolio(rows, equity=1_000.0, risk_pct=0.005, stop_n=2.0,
                              caps={"max_total_1n_risk_pct": 0.001})
    kinds = classify_row_status(rows, plan)
    assert STATUS_RISK_BLOCKED in kinds.values()


def test_capped_but_positive_stays_executable() -> None:
    row = _row("BIG", base_qty=1000)
    plan = allocate_portfolio([row], equity=10_000.0, risk_pct=0.005, stop_n=2.0,
                              caps={"max_total_1n_risk_pct": 0.02})
    assert plan["allocations"][0]["capped"] is True
    assert classify_row_status([row], plan)["BIG"] == STATUS_EXECUTABLE


def test_market_gate_zero_is_risk_blocked() -> None:
    class Gate:
        cap_scale = 0.0

    row = _row("GATED")
    capped = apply_market_cap([row], Gate())
    plan = allocate_portfolio(capped, equity=100_000.0, risk_pct=0.005, stop_n=2.0)
    assert capped[0]["decision"]["suggested_qty"]["long"] == 0
    assert classify_row_status(capped, plan)["GATED"] == STATUS_RISK_BLOCKED
