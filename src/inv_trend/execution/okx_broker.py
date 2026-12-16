"""OKX perpetual adapter behind the BrokerPort seam.

Only crypto perpetuals, only when the operator explicitly disables dry-run.
The adapter never decides size or side: it forwards an already-sized intent and
reports what the venue said, so a bad intent cannot be invented here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from .paper_router import PaperOrder


class _OkxClientLike(Protocol):
    def place_market_order(self, **kwargs: Any) -> dict[str, Any]: ...

    def positions(self, inst_type: str = "", inst_id: str = "") -> list[dict[str, Any]]: ...


class OkxBrokerAdapter:
    """Maps client order ids and symbols onto OKX inst ids."""

    name = "okx"

    def __init__(
        self,
        client: _OkxClientLike,
        *,
        inst_ids: Mapping[str, str] | None = None,
        dry_run: bool = True,
    ) -> None:
        self.client = client
        self.inst_ids = dict(inst_ids or {})
        self.dry_run = bool(dry_run)

    def _inst(self, symbol: str) -> str:
        return self.inst_ids.get(symbol, symbol)

    def submit(self, order: PaperOrder, price: float) -> dict[str, Any]:
        response = self.client.place_market_order(
            inst_id=self._inst(order.symbol),
            side=order.side.lower(),
            size=order.qty,
            client_order_id=order.client_order_id,
            dry_run=self.dry_run,
        )
        return {
            "client_order_id": order.client_order_id,
            "symbol": order.symbol,
            "inst_id": self._inst(order.symbol),
            "status": "DRY_RUN" if self.dry_run else "SUBMITTED",
            "dry_run": self.dry_run,
            "venue_response": response,
        }

    def positions(self) -> dict[str, float]:
        booked: dict[str, float] = {}
        for row in self.client.positions() or ():
            inst = str(row.get("instId") or "")
            if not inst:
                continue
            size = row.get("pos") or row.get("posSide") or 0
            try:
                booked[inst] = float(size)
            except (TypeError, ValueError):
                continue
        return booked

    def reconcile(self, expected: Mapping[str, float]) -> dict[str, Any]:
        booked = self.positions()
        symbols = sorted(set(booked) | set(expected))
        diffs = [
            {"inst_id": symbol, "booked": float(booked.get(symbol, 0.0)), "expected": float(expected.get(symbol, 0.0))}
            for symbol in symbols
            if abs(float(booked.get(symbol, 0.0)) - float(expected.get(symbol, 0.0))) > 1e-9
        ]
        return {"ok": not diffs, "diffs": diffs, "checked": len(symbols)}
