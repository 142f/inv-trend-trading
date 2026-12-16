"""行情提供方：响应校验、Yahoo/Binance/AlphaVantage 取数分支、持仓载荷解析。"""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from inv_trend.data import providers as p
from inv_trend.data.models import DownloadRequest, InstrumentConfig


def _instrument(symbol="AAA", source="AAA", license="provider terms apply") -> InstrumentConfig:
    return InstrumentConfig(
        symbol=symbol, source_symbol=source, asset_class="equity", market="US",
        instrument_type="spot", quote_currency="USD", timezone="UTC", session="us_equity",
        primary_source="yahoo", license=license,
    )


def _request(timeframe="D1", symbol="AAA") -> DownloadRequest:
    return DownloadRequest(
        instrument=_instrument(symbol=symbol),
        timeframe=timeframe,
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 5, tzinfo=timezone.utc),
    )


def _frame(rows=3) -> pd.DataFrame:
    stamps = pd.date_range("2026-01-01", periods=rows, freq="D", tz="UTC")
    return pd.DataFrame({"timestamp": stamps, "open": 1.0, "high": 2.0, "low": 0.5,
                         "close": 1.5, "volume": 10})


class _DummyProvider(p.AdapterDefaults):
    name = "dummy"


def test_validate_response_rejects_structurally_bad_frames():
    provider = _DummyProvider()
    provider.validate_response(_frame(), _request())
    with pytest.raises(ValueError, match="empty response"):
        provider.validate_response(pd.DataFrame(), _request())
    with pytest.raises(ValueError, match="missing columns"):
        provider.validate_response(pd.DataFrame({"timestamp": ["2026-01-01"]}), _request())
    bad_numeric = _frame()
    bad_numeric["close"] = "abc"
    with pytest.raises(ValueError, match="non-numeric close"):
        provider.validate_response(bad_numeric, _request())
    bad_stamp = _frame()
    bad_stamp["timestamp"] = "not-a-date"
    with pytest.raises(ValueError, match="invalid timestamps"):
        provider.validate_response(bad_stamp, _request())


def test_adapter_defaults_normalize_and_fetch_range_delegate():
    provider = _DummyProvider()
    provider.fetch = lambda request: "fetched"          # type: ignore[method-assign]
    assert provider.fetch_range(_request()) == "fetched"
    assert provider.normalize_symbol(" aapl ") == "AAPL"


def test_yahoo_provider_builds_adjclose_frame(monkeypatch):
    payload = {"chart": {"result": [{
        "timestamp": [1767225600, 1767312000],
        "indicators": {"quote": [{"open": [1.0, 2.0], "high": [1.5, 2.5], "low": [0.5, 1.5],
                                  "close": [1.2, 2.2], "volume": [10, 20]}],
                       "adjclose": [{"adjclose": [1.1, 2.1]}]},
    }]}}
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: json.dumps(payload).encode())
    result = p.YahooChartProvider().fetch(_request())
    assert "adjusted_close" in result.frame.columns
    assert result.metadata["research_only"] is True

    payload["chart"]["result"][0]["indicators"]["adjclose"] = [{"adjclose": [1.1]}]
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: json.dumps(payload).encode())
    result = p.YahooChartProvider().fetch(_request())
    assert "adjusted_close" not in result.frame.columns  # 长度不齐时不伪造复权价


def test_yahoo_provider_rejects_h4_and_empty_payload(monkeypatch):
    with pytest.raises(ValueError, match="only supports provider-native D1"):
        p.YahooChartProvider().fetch(_request(timeframe="H4"))
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: b'{"chart": {"result": []}}')
    with pytest.raises(RuntimeError, match="returned no data"):
        p.YahooChartProvider().fetch(_request())


def test_alpha_vantage_requires_key_and_parses_payload(monkeypatch):
    provider = p.AlphaVantageProvider()
    with pytest.raises(ValueError, match="only supports D1"):
        provider.fetch(_request(timeframe="H4"))
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    monkeypatch.setattr(p.os, "getenv", lambda name, default=None: None)
    with pytest.raises(RuntimeError, match="ALPHAVANTAGE_API_KEY"):
        provider.fetch(_request())

    payload = {"Time Series (Daily)": {
        "2026-01-02": {"1. open": "1", "2. high": "2", "3. low": "0.5", "4. close": "1.5",
                       "5. adjusted close": "1.4", "6. volume": "100"},
        "2026-01-03": {"1. open": "1", "2. high": "2", "3. low": "0.5", "4. close": "1.6",
                       "5. adjusted close": "1.5", "6. volume": "110"},
    }}
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: json.dumps(payload).encode())
    result = p.AlphaVantageProvider(api_key="k").fetch(_request())
    assert "adjusted_close" in result.frame.columns and len(result.frame) == 2

    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: json.dumps({"Note": "slow down"}).encode())
    with pytest.raises(RuntimeError, match="slow down"):
        p.AlphaVantageProvider(api_key="k").fetch(_request())


def test_binance_paginates_and_pages_advance(monkeypatch):
    first = [[1767225600000, "1", "2", "0.5", "1.5", "10", 1767311999999, "15", 3, "4", "5", "0"],
             [1767312000000, "1", "2", "0.5", "1.6", "11", 1767398399999, "16", 3, "4", "5", "0"]]
    second = [[1767398400000, "1", "2", "0.5", "1.7", "12", 1767484799999, "17", 3, "4", "5", "0"]]
    pages = [json.dumps(first).encode(), json.dumps(second).encode(), b"[]"]
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: pages.pop(0))
    monkeypatch.setattr(p.time, "sleep", lambda seconds: None)
    provider = p.BinanceKlineProvider(limit=2)
    result = provider.fetch(_request(timeframe="D1"))
    assert len(result.frame) == 3
    assert "is_complete" in result.frame.columns

    with pytest.raises(ValueError, match="unsupported Binance timeframe"):
        provider.fetch(_request(timeframe="W1"))


def test_binance_rejects_non_advancing_pagination(monkeypatch):
    stuck = [[1704067200000, "1", "2", "0.5", "1.5", "10", 1704067200000, "15", 3, "4", "5", "0"]] * 2
    monkeypatch.setattr(p, "get_bytes_with_retry", lambda *a, **k: json.dumps(stuck).encode())
    monkeypatch.setattr(p.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="did not advance"):
        p.BinanceKlineProvider(limit=2).fetch(_request())


def test_read_holdings_payload_json_filters_private_and_non_equity():
    payload = {
        "effectiveDate": "2026-01-31",
        "holdings": [
            {"ticker": "AAPL", "issuerName": "Apple Inc.", "percentageOfTotalNetAssets": "7.0",
             "securityTypeCode": "COM"},
            {"ticker": "BOND", "issuerName": "Some Bond", "percentageOfTotalNetAssets": "1.0",
             "securityTypeCode": "BND"},
            {"ticker": "SPCX", "issuerName": "Space Exploration Technologies",
             "percentageOfTotalNetAssets": "0.4", "securityTypeCode": "COM"},
        ],
    }
    frame, date = p._read_holdings_payload(json.dumps(payload).encode(), "x.json")
    assert list(frame["symbol"]) == ["AAPL"]
    assert date == "2026-01-31"
    assert {"symbol", "company_name", "weight"} <= set(frame.columns)


def test_read_holdings_payload_rejects_json_without_list():
    with pytest.raises(ValueError, match="holdings list"):
        p._read_holdings_payload(b'{"holdings": {"a": 1}}', "x.json")


def test_read_holdings_payload_parses_csv():
    frame, date = p._read_holdings_payload(b"symbol,weight\nAAPL,7\nMSFT,6\n", "x.csv")
    assert list(frame["symbol"]) == ["AAPL", "MSFT"]
    assert date is None


def test_read_holdings_payload_parses_xlsx():
    rows = [
        ["Fund holdings", None, None, None],
        ["", None, None, None],
        ["", "As of 01/31/2026", None, None],
        ["Name", "Ticker", "Weight", "Sector"],
        ["Apple Inc.", "AAPL", 7.0, "Tech"],
        ["Microsoft", "MSFT", 6.0, "Tech"],
    ]
    buffer = io.BytesIO()
    pd.DataFrame(rows).to_excel(buffer, sheet_name="holdings", header=False, index=False)
    frame, date = p._read_holdings_payload(buffer.getvalue(), "x.xlsx")
    assert list(frame["symbol"]) == ["AAPL", "MSFT"]
    assert date == "2026-01-31"
