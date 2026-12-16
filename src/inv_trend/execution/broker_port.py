"""Broker port: the seam a real adapter must implement, off by default.

Paper fills already exist; a live broker needs an explicit adapter and an
explicit switch.  Until one is registered, every call fails closed so a
decision can never reach a venue by accident.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from .paper_router import PaperOrder, PaperRouter


@runtime_checkable
class BrokerPort(Protocol):
    """Minimal surface a venue adapter must provide."""

    def submit(self, order: PaperOrder, price: float) -> dict[str, Any]: ...

    def positions(self) -> dict[str, float]: ...

    def reconcile(self, expected: Mapping[str, float]) -> dict[str, Any]: ...


class PaperBrokerAdapter:
    """The only adapter this repo ships: paper fills behind the same port."""

    name = "paper"

    def __init__(self, router: PaperRouter) -> None:
        self.router = router

    def submit(self, order: PaperOrder, price: float) -> dict[str, Any]:
        return self.router.submit(order, price)

    def positions(self) -> dict[str, float]:
        return self.router.positions()

    def reconcile(self, expected: Mapping[str, float]) -> dict[str, Any]:
        return self.router.reconcile(expected)


class FailClosedBroker:
    """Default port: refuses everything until a real adapter is wired in."""

    name = "fail_closed"

    def __init__(self, delegate: BrokerPort | None = None, *, enabled: bool = False) -> None:
        self.delegate = delegate
        self.enabled = bool(enabled)

    def _guard(self) -> BrokerPort:
        if not self.enabled:
            raise PermissionError("broker port disabled: no live trading in this repo")
        if self.delegate is None:
            raise RuntimeError("no broker adapter registered")
        return self.delegate

    def submit(self, order: PaperOrder, price: float) -> dict[str, Any]:
        return self._guard().submit(order, price)

    def positions(self) -> dict[str, float]:
        return self._guard().positions()

    def reconcile(self, expected: Mapping[str, float]) -> dict[str, Any]:
        return self._guard().reconcile(expected)


def build_broker(name: str, *, router: PaperRouter | None = None, client: Any = None) -> BrokerPort:
    """Factory with an explicit allow-list; unknown names fail closed."""

    if name == "paper":
        if router is None:
            raise ValueError("paper broker requires a PaperRouter")
        return PaperBrokerAdapter(router)
    if name == "okx":
        if client is None:
            raise ValueError("okx broker requires a client")
        from .okx_broker import OkxBrokerAdapter

        return OkxBrokerAdapter(client)
    if name in {"", "none", "fail_closed"}:
        return FailClosedBroker()
    raise ValueError(f"unknown broker: {name}")
