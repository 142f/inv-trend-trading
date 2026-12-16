"""行情提供方：重试退避、官方持仓 CSV/XLSX/JSON 解析与全部拒绝分支。"""

from __future__ import annotations

import io
import json
from urllib.error import HTTPError, URLError

import pandas as pd
import pytest

from inv_trend.data import providers as p


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def test_retry_helper_retries_429_with_retry_after(monkeypatch):
    calls = {"n": 0}
    sleeps = []

    class _Err(HTTPError):
        def __init__(self):
            super().__init__("http://x", 429, "rate limited", {"Retry-After": "2"}, io.BytesIO(b""))

    def fake_urlopen(request, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _Err()
        return _Response(b"payload")

    monkeypatch.setattr(p, "urlopen", fake_urlopen)
    monkeypatch.setattr(p.time, "sleep", lambda seconds: sleeps.append(seconds))
    assert p.get_bytes_with_retry("http://x", timeout=1, retries=2) == b"payload"
    assert calls["n"] == 2
    assert sleeps and sleeps[0] >= 2          # 429 的 Retry-After 至少被尊重一次


def test_retry_helper_retries_network_errors_then_raises(monkeypatch):
    attempts = {"n": 0}

    def always_url_error(request, timeout):
        attempts["n"] += 1
        raise URLError("dns down")

    monkeypatch.setattr(p, "urlopen", always_url_error)
    monkeypatch.setattr(p.time, "sleep", lambda seconds: None)
    with pytest.raises(URLError, match="dns down"):
        p.get_bytes_with_retry("http://x", timeout=1, retries=2)
    assert attempts["n"] == 2


def test_retry_helper_does_not_retry_client_errors(monkeypatch):
    def bad_request(request, timeout):
        raise HTTPError("http://x", 400, "bad", {}, io.BytesIO(b""))

    monkeypatch.setattr(p, "urlopen", bad_request)
    with pytest.raises(HTTPError):
        p.get_bytes_with_retry("http://x", timeout=1, retries=3)


def _holdings_csv(tmp_path, rows, *, name="holdings.csv") -> str:
    path = tmp_path / name
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def test_holdings_provider_accepts_alias_columns_and_scales_percent(tmp_path):
    source = _holdings_csv(tmp_path, {
        "holding ticker": ["aapl", "msft"],
        "holding name": ["Apple", "Microsoft"],
        "weight (%)": ["7.5", "6.0"],
        "as of": ["2026-01-31", "2026-01-31"],
        "etf": ["spy", "spy"],
    })
    frame = p.HoldingsCsvProvider(source).fetch(top=1)
    assert list(frame.columns[:1]) == ["symbol"]
    assert frame.loc[0, "symbol"] == "AAPL"
    assert frame.loc[0, "weight"] == pytest.approx(0.075)   # 百分比被归一
    assert frame.loc[0, "fund"] == "SPY"
    assert frame.loc[0, "rank"] == 1
    assert len(frame) == 1                                   # top 截断
    assert frame.loc[0, "snapshot_date"] == "2026-01-31"
    assert frame.loc[0, "data_source"] == "official_etf_holdings_csv"


def test_holdings_provider_uses_fund_argument_when_column_missing(tmp_path):
    source = _holdings_csv(tmp_path, {
        "symbol": ["AAA"], "weight": [0.2], "snapshot_date": ["2026-01-31"],
    })
    frame = p.HoldingsCsvProvider(source, fund="qqq").fetch()
    assert frame.loc[0, "fund"] == "QQQ"


def test_holdings_provider_rejects_bad_inputs(tmp_path):
    with pytest.raises(ValueError, match="top must be positive"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"], "weight": [1]})).fetch(top=0)

    with pytest.raises(ValueError, match="must contain symbol/ticker and weight"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"]}, name="a.csv")).fetch()

    with pytest.raises(ValueError, match="snapshot_date must come from the source or caller"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"], "weight": [1]},
                                            name="b.csv"), fund="QQQ").fetch()

    with pytest.raises(ValueError, match="fund must come from the source or caller"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"], "weight": [1],
                                                       "snapshot_date": ["2026-01-31"]},
                                            name="c.csv")).fetch()

    with pytest.raises(ValueError, match="exactly one supported fund"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"], "weight": [1],
                                                       "snapshot_date": ["2026-01-31"],
                                                       "fund": ["IVV"]},
                                            name="d.csv")).fetch()

    with pytest.raises(ValueError, match="non-empty and unique"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A", "A"], "weight": [1, 2],
                                                       "snapshot_date": ["2026-01-31"] * 2,
                                                       "fund": ["QQQ", "QQQ"]},
                                            name="e.csv")).fetch()

    with pytest.raises(ValueError, match="weights must be positive"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A"], "weight": [0],
                                                       "snapshot_date": ["2026-01-31"],
                                                       "fund": ["QQQ"]},
                                            name="f.csv")).fetch()

    with pytest.raises(ValueError, match="exactly one snapshot_date"):
        p.HoldingsCsvProvider(_holdings_csv(tmp_path, {"symbol": ["A", "B"], "weight": [1, 2],
                                                       "snapshot_date": ["2026-01-30", "2026-01-31"],
                                                       "fund": ["QQQ", "QQQ"]},
                                            name="g.csv")).fetch()


def test_holdings_provider_reads_https_json(monkeypatch):
    payload = {
        "holdings": [
            {"ticker": "AAPL", "issuerName": "Apple", "percentageOfTotalNetAssets": "7.0",
             "securityTypeCode": "COM"},
        ],
        "effectiveDate": "2026-01-31",
    }
    monkeypatch.setattr(p, "urlopen", lambda url, timeout: _Response(json.dumps(payload).encode()))
    frame = p.HoldingsCsvProvider("https://example.invalid/holdings?f=qqq", fund="QQQ").fetch()
    assert frame.loc[0, "symbol"] == "AAPL"
    assert frame.loc[0, "snapshot_date"] == "2026-01-31"


def test_holdings_provider_reads_binary_xlsx(tmp_path):
    rows = [["h", None, None], [None, None, None], [None, "As of 01/31/2026", None],
            ["Name", "Ticker", "Weight", "Sector"], ["Apple", "AAPL", 7.0, "Tech"]]
    buffer = io.BytesIO()
    pd.DataFrame(rows).to_excel(buffer, sheet_name="holdings", header=False, index=False)
    path = tmp_path / "holdings.xlsx"
    path.write_bytes(buffer.getvalue())
    frame = p.HoldingsCsvProvider(str(path), fund="QQQ").fetch()  # 非 .csv → 走二进制解析
    assert frame.loc[0, "symbol"] == "AAPL"
    assert frame.loc[0, "snapshot_date"] == "2026-01-31"


def test_dukascopy_frame_parses_payloads_and_rejects_unknown_shape():
    frame = p._dukascopy_frame({"data": [{"time": 1767225600000, "open": 1, "high": 2, "low": 0.5,
                                          "close": 1.5, "volume": 10}]})
    assert list(frame.columns)[0] == "timestamp"
    assert pd.api.types.is_datetime64_any_dtype(frame["timestamp"])
    with pytest.raises(RuntimeError, match="unexpected Dukascopy"):
        p._dukascopy_frame({"data": [{"open": 1}]})
