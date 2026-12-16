"""Paper order router: the missing link between a decision and a position.

Nothing here talks to a broker.  It exists so a decision can be turned into an
order, filled at a modelled price, booked into positions, and reconciled -- all
offline and reproducible.  Real routing stays out of scope until a broker port
is added and explicitly enabled.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PaperOrder:
    """One client order; the id is the idempotency key."""

    client_order_id: str
    symbol: str
    side: str
    qty: float

    def __post_init__(self) -> None:
        if not self.client_order_id:
            raise ValueError("client_order_id is required")
        if self.side not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        if self.qty <= 0:
            raise ValueError("qty must be positive")


class PaperRouter:
    """Idempotent paper fills with an explicit on/off switch."""

    def __init__(
        self,
        store_path: str | Path,
        *,
        slippage_bps: float = 5.0,
        commission_bps: float = 10.0,
        allow_trading: bool = False,
    ) -> None:
        if slippage_bps < 0 or commission_bps < 0:
            raise ValueError("costs cannot be negative")
        self.store_path = Path(store_path)
        self.slippage_bps = float(slippage_bps)
        self.commission_bps = float(commission_bps)
        self.allow_trading = bool(allow_trading)

    # -- state ---------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        if not self.store_path.is_file():
            return {"orders": {}, "positions": {}}
        try:
            payload = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"orders": {}, "positions": {}}
        payload.setdefault("orders", {})
        payload.setdefault("positions", {})
        return payload

    def _save(self, state: Mapping[str, Any]) -> None:
        from inv_trend.infra.文件操作 import atomic_write

        atomic_write(
            self.store_path,
            json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"),
            replace=True,
        )

    # -- api -----------------------------------------------------------
    def submit(self, order: PaperOrder, price: float) -> dict[str, Any]:
        """Fill immediately at ``price`` plus slippage and commission."""

        if not self.allow_trading:
            raise PermissionError("paper router disabled: pass allow_trading=True")
        if price <= 0:
            raise ValueError("price must be positive")
        state = self._load()
        existing = state["orders"].get(order.client_order_id)
        if existing is not None:
            return {**existing, "duplicate": True}
        slip = self.slippage_bps / 10_000.0
        fill_price = price * (1.0 + slip if order.side == "BUY" else 1.0 - slip)
        notional = abs(fill_price * order.qty)
        commission = notional * self.commission_bps / 10_000.0
        signed = order.qty if order.side == "BUY" else -order.qty
        positions = state["positions"]
        positions[order.symbol] = float(positions.get(order.symbol, 0.0)) + signed
        record = {
            "client_order_id": order.client_order_id,
            "symbol": order.symbol,
            "side": order.side,
            "qty": order.qty,
            "status": "FILLED",
            "fill_price": round(fill_price, 6),
            "commission": round(commission, 6),
            "filled_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "duplicate": False,
        }
        state["orders"][order.client_order_id] = record
        self._save(state)
        return record

    def positions(self) -> dict[str, float]:
        return {key: float(value) for key, value in self._load()["positions"].items()}

    def reconcile(self, expected: Mapping[str, float]) -> dict[str, Any]:
        """Compare booked positions with an external snapshot."""

        booked = self.positions()
        symbols = sorted(set(booked) | set(expected))
        diffs = []
        for symbol in symbols:
            mine = float(booked.get(symbol, 0.0))
            theirs = float(expected.get(symbol, 0.0))
            if abs(mine - theirs) > 1e-9:
                diffs.append({"symbol": symbol, "booked": mine, "expected": theirs})
        return {"ok": not diffs, "diffs": diffs, "checked": len(symbols)}


def intents_from_rows(rows: Any, *, as_of: str) -> list[dict[str, Any]]:
    """Map decision rows to order intents; never sizes or prices on its own."""

    intents: list[dict[str, Any]] = []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        decision = row.get("decision") or {}
        rating = decision.get("rating") or {}
        qty = (decision.get("suggested_qty") or {})
        direction = str(rating.get("direction") or "")
        if str(rating.get("grade") or "") != "A" or direction not in {"long", "short"}:
            continue
        size = qty.get(direction)
        if not size or float(size) <= 0:
            continue
        symbol = str(row.get("symbol") or "")
        side = "BUY" if direction == "long" else "SELL"
        intents.append(
            {
                "client_order_id": f"{as_of}:{symbol}:{side}",
                "symbol": symbol,
                "side": side,
                "qty": float(size),
                "reason": f"grade A {direction}，面板建议 {size} 股",
            }
        )
    return intents


def plan_from_payload(
    payload: Mapping[str, Any],
    *,
    now: Any = None,
    max_age_days: int = 4,
) -> dict[str, Any]:
    """Turn a delivered panel payload into a reviewable order plan."""

    from datetime import datetime, timezone

    as_of = str(payload.get("as_of") or "")
    if not as_of:
        raise ValueError("payload has no as_of")
    clock = now or datetime.now(timezone.utc)
    stamp = datetime.fromisoformat(as_of).replace(tzinfo=timezone.utc)
    age_days = (clock - stamp).total_seconds() / 86400.0
    intents = intents_from_rows(payload.get("rows") or (), as_of=as_of)
    return {
        "schema": "paper_plan/v1",
        "as_of": as_of,
        "age_days": round(age_days, 3),
        "stale": age_days > float(max_age_days),
        "intents": intents,
        "note": "只生成意图，不自动下单；过期数据必须显式 --allow-stale 才可确认",
    }
