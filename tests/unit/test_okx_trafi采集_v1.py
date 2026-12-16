"""OKX Trafi 采集链的假客户端合同（此前大量分支未覆盖）。"""

from __future__ import annotations

import io
import urllib.error
from datetime import datetime, timezone

import pytest

from inv_trend.data import okx_trafi as t
from inv_trend.data.okx_trafi import TrafiTransportError


class _FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, *, status: int = 200, headers: dict | None = None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _FakeOpener:
    def __init__(self, response=None, error: Exception | None = None, captured: list | None = None):
        self.response = response
        self.error = error
        self.captured = captured if captured is not None else []

    def open(self, request, timeout=None):
        self.captured.append((request.full_url, timeout))
        if self.error is not None:
            raise self.error
        return self.response


def test_http_transport_adds_query_and_retry_after(monkeypatch):
    captured: list = []
    opener = _FakeOpener(_FakeResponse(b'{"ok":1}', headers={"Retry-After": "7"}), captured=captured)
    monkeypatch.setattr(t.urllib.request, "build_opener", lambda *handlers: opener)
    status, payload = t.HttpTransport(timeout=3.5)(t.OKX_BASE + "/api/v5/test", {"a": "1", "b": "二"})
    assert status == 200
    assert payload == {"ok": 1, "_retry_after_s": "7"}
    assert captured[0][0].startswith(t.OKX_BASE + "/api/v5/test?a=1")
    assert captured[0][1] == 3.5


def test_http_transport_without_params_or_headers(monkeypatch):
    monkeypatch.setattr(t.urllib.request, "build_opener", lambda *handlers: _FakeOpener(_FakeResponse(b'[1]')))
    status, payload = t.HttpTransport()(t.OKX_BASE + "/api/v5/test", {})
    assert (status, payload) == (200, [1])


def test_http_transport_returns_error_body_and_retry_after(monkeypatch):
    exc = urllib.error.HTTPError(
        url=t.OKX_BASE, code=429, msg="too many", hdrs={"Retry-After": "9"},
        fp=io.BytesIO(b'{"code":"50011"}'),
    )
    monkeypatch.setattr(t.urllib.request, "build_opener", lambda *handlers: _FakeOpener(error=exc))
    status, payload = t.HttpTransport()(t.OKX_BASE, {})
    assert status == 429
    assert payload["code"] == "50011"
    assert payload["_retry_after_s"] == "9"


def test_http_transport_wraps_network_errors(monkeypatch):
    monkeypatch.setattr(
        t.urllib.request, "build_opener",
        lambda *handlers: _FakeOpener(error=urllib.error.URLError("dns down")),
    )
    with pytest.raises(TrafiTransportError, match="dns down"):
        t.HttpTransport()(t.OKX_BASE, {})


def test_proxy_handler_is_used_when_configured(monkeypatch):
    seen: list = []

    def build(*handlers):
        seen.extend(handlers)
        return _FakeOpener(_FakeResponse(b'{}'))

    monkeypatch.setattr(t.urllib.request, "build_opener", build)
    t.HttpTransport(proxy="http://127.0.0.1:7890")(t.OKX_BASE, {})
    assert seen and isinstance(seen[0], t.urllib.request.ProxyHandler)


def test_safe_json_and_retry_after_helpers():
    assert t._safe_json("") == {}
    assert t._safe_json("{bad")["raw"] == "{bad"
    assert t._retry_after({"_retry_after_s": "2.5"}) == 2.5
    assert t._retry_after({"_retry_after_s": "abc"}) is None
    assert t._retry_after({"other": 1}) is None
    assert t._retry_after(["not", "mapping"]) is None


class FakeClient:
    """只实现 collect() 用到的 6 个方法；不碰网络。"""

    def __init__(self, *, fail_instruments=(), fail_tickers=(), fail_probes=(), cg_rows=None):
        self.fail_instruments = set(fail_instruments)
        self.fail_tickers = set(fail_tickers)
        self.fail_probes = set(fail_probes)
        self.cg_rows = cg_rows if cg_rows is not None else []
        self.calls: list[str] = []

    def instruments(self, inst_type):
        self.calls.append("instruments:" + inst_type)
        if inst_type in self.fail_instruments:
            raise t.TrafiError("interface offline")
        return self.specs[inst_type]

    def tickers(self, inst_type):
        if inst_type in self.fail_tickers:
            raise t.TrafiError("tickers unavailable")
        return [
            {"instId": spec["instId"], "last": "100", "open24h": "90", "vol24h": "5",
             "volCcy24h": "7", "ts": "1763683200000"}
            for spec in self.specs[inst_type] if spec.get("state") == "live"
        ]

    def funding(self, inst_id):
        if "funding" in self.fail_probes:
            raise t.TrafiError("funding unavailable")
        return {"fundingRate": "0.0001", "fundingTime": "1763683200000",
                "nextFundingTime": "1763712000000", "premium": "0.01"}

    def mark_price(self, inst_id, inst_type):
        if "mark" in self.fail_probes:
            raise t.TrafiError("mark unavailable")
        return {"markPx": "101"}

    def index_ticker(self, ref):
        if "index" in self.fail_probes:
            raise t.TrafiError("index unavailable")
        return {"idxPx": "100"}

    def raw_json(self, path, params, *, base=None):
        return self.cg_rows


def _specs():
    equity = sorted(t.US_EQUITY_TICKERS)[0]
    commodity = sorted(t.COMMODITY_TICKERS)[0]
    swap_live = {
        "instId": equity + "-USDT-SWAP", "instType": "SWAP", "state": "live", "lever": "5",
        "ctVal": "1", "ctValCcy": equity, "tickSz": "0.01", "lotSz": "1", "listTime": "1700000000000",
        "settleCcy": "USDT",
    }
    swap_non_usdt = {"instId": equity + "-USD-SWAP", "instType": "SWAP", "state": "live"}
    swap_commodity = {
        "instId": commodity + "-USDT-SWAP", "instType": "SWAP", "state": "live", "settleCcy": "USDT",
    }
    swap_dead = {"instId": "SUSPENDED-USDT-SWAP", "instType": "SWAP", "state": "suspend"}
    future = {
        "instId": equity + "-USD-261225", "instType": "FUTURES", "state": "live",
        "uly": equity + "-USD", "expTime": "1798761600000",
    }
    return {"SWAP": [swap_live, swap_non_usdt, swap_commodity, swap_dead], "FUTURES": [future]}


def _client(**kwargs):
    client = FakeClient(**kwargs)
    client.specs = _specs()
    return client


def _cg_rows():
    return [
        {"symbol": "btc", "name": "Bitcoin", "market_cap_rank": 1, "market_cap": 1e12},
        {"symbol": "usdt", "name": "Tether", "market_cap_rank": 3, "market_cap": 1e11},
        {"symbol": "wbtc", "name": "Wrapped BTC", "market_cap_rank": 9, "market_cap": 1e10},
    ]


def test_collect_builds_rows_and_reports_gaps():
    snapshot = t.collect(_client(cg_rows=_cg_rows()), crypto_limit=5,
                         now=datetime(2026, 11, 21, tzinfo=timezone.utc))
    assert snapshot["schema"] == "okx_trafi/v1"
    assert snapshot["research_only"] is True
    assert snapshot["inst_types"]["SWAP"]["available"] is True
    ids = [row["inst_id"] for row in snapshot["rows"]]
    # 非 USDT 本位的 SWAP 被排除，停用合约不进快照
    assert all(not i.endswith("-USD-SWAP") for i in ids)
    assert all("SUSPENDED" not in i for i in ids)
    # 期货行保留，且不带资金费探针
    futures = [row for row in snapshot["rows"] if row["market_type"].endswith("_future")]
    assert futures and futures[0]["funding_rate"] is None
    # 市值榜里被剔除的稳定币/封装资产进 crypto_excluded
    kinds = {item["symbol"]: item["kind"] for item in snapshot["crypto_excluded"]}
    assert kinds["USDT"] == "stablecoin" and kinds["WBTC"] == "wrapped"
    assert snapshot["crypto_top"][0]["symbol"] == "BTC"
    assert snapshot["counts"]["rows"] == len(snapshot["rows"])
    assert snapshot["counts"]["us_total"] >= 1
    # BTC 在市值榜但没有 -USDT-SWAP：记缺口，不拿现货顶替
    gap_fields = {g["field"] for g in snapshot["gaps"]}
    assert "crypto:BTC" in gap_fields


def test_collect_records_probe_gaps_instead_of_faking_values():
    snapshot = t.collect(_client(fail_probes=("funding", "mark", "index"), cg_rows=_cg_rows()),
                         now=datetime(2026, 11, 21, tzinfo=timezone.utc))
    fields = {g["field"] for g in snapshot["gaps"]}
    assert any(f.startswith("funding:") for f in fields)
    assert any(f.startswith("mark:") for f in fields)
    assert any(f.startswith("index:") for f in fields)
    row = next(r for r in snapshot["rows"] if r["market_type"].endswith("_perp"))
    assert row["funding_rate"] is None and row["mark_px"] is None and row["index_px"] is None
    assert "funding_rate" in row["null_fields"]


def test_collect_marks_unavailable_instrument_type():
    snapshot = t.collect(_client(fail_instruments=("FUTURES",), cg_rows=_cg_rows()),
                         now=datetime(2026, 11, 21, tzinfo=timezone.utc))
    assert snapshot["inst_types"]["FUTURES"]["available"] is False
    assert any(g["field"] == "instruments:FUTURES" for g in snapshot["gaps"])
    assert all(not str(r["market_type"]).endswith("_future") for r in snapshot["rows"])


def test_collect_survives_missing_tickers():
    snapshot = t.collect(_client(fail_tickers=("SWAP",), cg_rows=None),
                          now=datetime(2026, 11, 21, tzinfo=timezone.utc))
    fields = {g["field"] for g in snapshot["gaps"]}
    assert "tickers:SWAP" in fields
    swap_rows = [r for r in snapshot["rows"] if str(r["market_type"]).endswith("_perp")]
    assert swap_rows and all(row["last"] is None for row in swap_rows)
    assert all("last" in row["null_fields"] for row in swap_rows)


def test_fetch_crypto_top_reports_gap_when_source_fails():
    class Boom(FakeClient):
        def raw_json(self, path, params, *, base=None):
            raise t.TrafiTransportError("coingecko down")

    picked, gap = t.fetch_crypto_top(Boom())
    assert picked == [] and gap["field"] == "crypto_top"

    picked, gap = t.fetch_crypto_top(FakeClient(cg_rows={"unexpected": True}))
    assert picked == [] and "非预期" in gap["reason"]


def test_fetch_crypto_top_applies_limit_and_records_ranked_at():
    rows = [{"symbol": "c%d" % i, "name": "C%d" % i, "market_cap_rank": i, "market_cap": 1}
            for i in range(1, 40)]
    picked, gap = t.fetch_crypto_top(FakeClient(cg_rows=rows), limit=3,
                                     now=datetime(2026, 11, 21, tzinfo=timezone.utc))
    assert gap is None and len(picked) == 3
    assert picked[0]["rank_source"].startswith("coingecko")
    assert picked[0]["ranked_at_utc8"]
