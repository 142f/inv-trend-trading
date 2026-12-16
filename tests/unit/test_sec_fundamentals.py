"""SEC companyfacts parser and adapter contract tests (no network)."""

from __future__ import annotations

import json

import pytest

from inv_trend.data.fundamentals import (
    SecEdgarClient,
    parse_cik_map,
    parse_company_facts,
)


def _facts() -> dict:
    return {
        "cik": "0000320193",
        "facts": {
            "dei": {
                "EntityCommonStockSharesOutstanding": {"units": {"shares": [
                    {"end": "2026-09-26", "val": 14_532_259_000, "form": "10-K", "filed": "2026-11-03"},
                ]}},
            },
            "us-gaap": {
                "EarningsPerShareDiluted": {"units": {"USD/shares": [
                    {"start": "2025-09-28", "end": "2026-09-26", "val": 8.98,
                     "form": "10-K", "fp": "FY", "filed": "2026-11-03"},
                ]}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [
                    {"start": "2025-09-28", "end": "2026-09-26", "val": 145_097_000_000,
                     "form": "10-K", "fp": "FY", "filed": "2026-11-03"},
                ]}},
                "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [
                    {"start": "2025-09-28", "end": "2026-09-26", "val": 9_041_000_000,
                     "form": "10-K", "fp": "FY", "filed": "2026-11-03"},
                ]}},
                "StockholdersEquity": {"units": {"USD": [
                    {"end": "2026-09-26", "val": 112_093_000_000, "form": "10-K", "filed": "2026-11-03"},
                ]}},
                # Older declared tag must not shadow the newer cash-paid tag.
                "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": [
                    {"start": "2019-11-04", "end": "2020-11-01", "val": 13.0,
                     "form": "10-K", "fp": "FY", "filed": "2020-12-18"},
                ]}},
                "CommonStockDividendsPerShareCashPaid": {"units": {"USD/shares": [
                    {"start": "2024-11-04", "end": "2025-11-02", "val": 2.36,
                     "form": "10-K", "fp": "FY", "filed": "2025-12-18"},
                ]}},
            },
        },
    }


def test_parse_company_facts_normalizes_per_share_values():
    parsed = parse_company_facts(_facts(), price=350.0)
    assert parsed["status"] == "complete"
    assert parsed["eps"] == pytest.approx(8.98)
    assert parsed["fcf_per_share"] == pytest.approx((145_097 - 9_041) * 1e6 / 14_532_259_000)
    assert parsed["book_value_per_share"] == pytest.approx(112_093e6 / 14_532_259_000)
    assert parsed["dividend_per_share"] == pytest.approx(2.36)
    assert parsed["pe"] == pytest.approx(350.0 / 8.98)
    assert parsed["fiscal_end"] == "2026-09-26"
    assert parsed["missing"] == []


def test_parse_company_facts_records_missing_tags_not_zero():
    payload = {"cik": "1", "facts": {"us-gaap": {}, "dei": {}}}
    parsed = parse_company_facts(payload, price=100.0)
    assert parsed["status"] == "partial"
    assert parsed["eps"] is None
    assert parsed["fcf_per_share"] is None
    assert "eps" in parsed["missing"]
    assert "operating_cash_flow" in parsed["missing"]
    assert "shares_outstanding" in parsed["missing"]


def test_parse_cik_map_pads_to_ten_digits():
    mapping = parse_cik_map({"0": {"cik_str": 320193, "ticker": "aapl"},
                             "1": {"cik_str": "789019", "ticker": "MSFT"}})
    assert mapping == {"AAPL": "0000320193", "MSFT": "0000789019"}


class FakeSecTransport:
    def __init__(self, payloads):
        self.payloads = payloads
        self.urls = []

    def __call__(self, url, headers):
        self.urls.append(url)
        body = json.dumps(self.payloads[url]).encode("utf-8")
        return 200, body


def test_client_fetches_and_caches_without_network(tmp_path):
    tickers_url = "https://www.sec.gov/files/company_tickers.json"
    facts_url = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
    transport = FakeSecTransport({
        tickers_url: {"0": {"cik_str": 320193, "ticker": "AAPL"}},
        facts_url: _facts(),
    })
    client = SecEdgarClient(transport=transport, sleep=lambda _: None)
    payload = client.fetch_fundamentals(["AAPL"], {"AAPL": 350.0}, raw_dir=tmp_path)
    assert payload["counts"] == {"requested": 1, "parsed": 1, "gaps": 0}
    assert payload["rows"]["AAPL"]["symbol"] == "AAPL"
    assert payload["rows"]["AAPL"]["cik"] == "0000320193"
    assert (tmp_path / "AAPL.json").is_file()


def test_client_records_gap_for_unknown_ticker(tmp_path):
    tickers_url = "https://www.sec.gov/files/company_tickers.json"
    transport = FakeSecTransport({tickers_url: {"0": {"cik_str": 1, "ticker": "AAPL"}}})
    client = SecEdgarClient(transport=transport, sleep=lambda _: None)
    payload = client.fetch_fundamentals(["NOPE"], {}, raw_dir=tmp_path)
    assert payload["counts"]["parsed"] == 0
    assert payload["gaps"][0]["symbol"] == "NOPE"
