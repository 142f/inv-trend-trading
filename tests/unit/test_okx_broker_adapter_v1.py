from __future__ import annotations

from inv_trend.adapters.execution.broker_port import BrokerPort, build_broker
from inv_trend.adapters.execution.okx_broker import OkxBrokerAdapter
from inv_trend.adapters.execution.paper_router import PaperOrder


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._positions = [{"instId": "BTC-USDT-SWAP", "pos": "2"}]

    def place_market_order(self, **kwargs):
        self.calls.append(kwargs)
        return {"code": "0", "data": [{"ordId": "42"}]}

    def positions(self, inst_type: str = "", inst_id: str = ""):
        return list(self._positions)


def test_dry_run_is_the_default() -> None:
    client = _FakeClient()
    adapter = OkxBrokerAdapter(client, inst_ids={"BTC": "BTC-USDT-SWAP"})
    record = adapter.submit(PaperOrder("c1", "BTC", "BUY", 1), price=0.0)
    assert record["status"] == "DRY_RUN"
    assert client.calls[0]["inst_id"] == "BTC-USDT-SWAP"
    assert client.calls[0]["side"] == "buy"
    assert client.calls[0]["dry_run"] is True


def test_live_flag_must_be_explicit() -> None:
    client = _FakeClient()
    adapter = OkxBrokerAdapter(client, dry_run=False)
    assert adapter.submit(PaperOrder("c1", "BTC", "SELL", 1), price=0.0)["status"] == "SUBMITTED"
    assert client.calls[0]["dry_run"] is False


def test_positions_and_reconcile_use_inst_ids() -> None:
    adapter = OkxBrokerAdapter(_FakeClient())
    assert adapter.positions() == {"BTC-USDT-SWAP": 2.0}
    assert adapter.reconcile({"BTC-USDT-SWAP": 2.0})["ok"] is True
    drift = adapter.reconcile({"BTC-USDT-SWAP": 1.0})
    assert drift["ok"] is False and drift["diffs"][0]["booked"] == 2.0


def test_adapter_satisfies_the_port_and_factory() -> None:
    client = _FakeClient()
    adapter = OkxBrokerAdapter(client)
    assert isinstance(adapter, BrokerPort)
    assert build_broker("okx", client=client).name == "okx"
