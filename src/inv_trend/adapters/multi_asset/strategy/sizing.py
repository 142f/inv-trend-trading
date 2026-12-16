"""Position sizing helpers."""

from __future__ import annotations

import math

from inv_trend.core.数量步长_v1 import floor_to_step


def risk_sized_qty(
    equity: float,
    unit_1n_risk_pct: float,
    n: float,
    point_value: float,
    qty_step: float,
) -> float:
    if equity <= 0 or unit_1n_risk_pct <= 0 or n <= 0 or point_value <= 0:
        return 0.0
    raw_qty = equity * unit_1n_risk_pct / (n * point_value)
    return _round_down(raw_qty, qty_step)


# Backwards-compatible alias: the underscore name is still imported by the
# strategy package exports and by tests. New code should use risk_sized_qty.
_risk_sized_qty = risk_sized_qty


def _round_down(value: float, step: float) -> float:
    if not math.isfinite(step) or step <= 0:
        return float(value)
    return floor_to_step(value, step, name="sized quantity")
