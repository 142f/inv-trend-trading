from __future__ import annotations

from pathlib import Path

import pytest

from inv_trend.adapters.execution.broker_port import (
    BrokerPort,
    FailClosedBroker,
    PaperBrokerAdapter,
    build_broker,
)
from inv_trend.adapters.execution.paper_router import PaperOrder, PaperRouter


def _adapter(tmp_path: Path) -> PaperBrokerAdapter:
    return PaperBrokerAdapter(PaperRouter(tmp_path / "state.json", allow_trading=True))


def test_default_port_fails_closed() -> None:
    port = FailClosedBroker()
    with pytest.raises(PermissionError):
        port.submit(PaperOrder("c1", "AAPL", "BUY", 1), price=100.0)


def test_enabled_without_adapter_is_an_error() -> None:
    port = FailClosedBroker(enabled=True)
    with pytest.raises(RuntimeError):
        port.positions()


def test_paper_adapter_implements_the_port(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path)
    assert isinstance(adapter, BrokerPort)
    record = adapter.submit(PaperOrder("c1", "AAPL", "BUY", 2), price=50.0)
    assert record["status"] == "FILLED"
    assert adapter.positions()["AAPL"] == pytest.approx(2.0)
    assert adapter.reconcile({"AAPL": 2.0})["ok"] is True


def test_fail_closed_delegates_only_when_enabled(tmp_path: Path) -> None:
    port = FailClosedBroker(_adapter(tmp_path), enabled=True)
    assert port.submit(PaperOrder("c1", "MSFT", "BUY", 1), price=10.0)["status"] == "FILLED"


def test_factory_allow_list(tmp_path: Path) -> None:
    assert build_broker("paper", router=PaperRouter(tmp_path / "s.json")).name == "paper"
    assert build_broker("none").name == "fail_closed"
    with pytest.raises(ValueError):
        build_broker("binance")
    with pytest.raises(ValueError):
        build_broker("paper")
