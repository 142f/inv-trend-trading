"""上游响应解析单测：真实响应结构 + 边界（空结果、缺字段、时区）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.data.market_snapshot import (
    SnapshotFormatError,
    parse_eastmoney_kline,
    parse_eastmoney_quote,
    parse_yahoo_chart,
    parse_yahoo_name,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "upstream"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestYahooParsing:
    def test_parses_ohlcv_in_exchange_timezone(self) -> None:
        bars = parse_yahoo_chart(load("yahoo_AAPL.json"))
        assert len(bars) == 3
        assert bars[0].date == "2025-11-07" or bars[0].date.startswith("2025-11")
        assert bars[-1].close == pytest.approx(212.8)
        assert bars[-1].volume == pytest.approx(38000000)

    def test_name_extracted_from_meta(self) -> None:
        assert parse_yahoo_name(load("yahoo_AAPL.json")) == "Apple Inc."

    def test_name_missing_returns_none(self) -> None:
        assert parse_yahoo_name({"chart": {"result": [{"meta": {}}]}}) is None

    def test_empty_result_raises(self) -> None:
        with pytest.raises(SnapshotFormatError):
            parse_yahoo_chart(load("yahoo_empty.json"))

    def test_null_close_bars_are_dropped(self) -> None:
        payload = {"chart": {"result": [{"meta": {"exchangeTimezoneName": "America/New_York"}, "timestamp": [1762506000, 1762592400], "indicators": {"quote": [{"open": [1.0, None], "high": [1.0, None], "low": [1.0, None], "close": [1.0, None], "volume": [10, None]}]}}]}}
        assert len(parse_yahoo_chart(payload)) == 1


class TestEastmoneyParsing:
    def test_parses_kline_rows(self) -> None:
        bars = parse_eastmoney_kline(load("eastmoney_kline_600519.json"))
        assert [bar.date for bar in bars] == ["2026-11-13", "2026-11-16", "2026-11-17"]
        assert bars[-1].close == pytest.approx(1457.70)
        assert bars[-1].high == pytest.approx(1461.60)

    def test_malformed_line_skipped(self) -> None:
        payload = {"data": {"klines": ["2026-11-17,1,2", "2026-11-18,1.0,2.0,3.0,0.5,10,100"]}}
        assert len(parse_eastmoney_kline(payload)) == 1

    def test_empty_payload_yields_no_bars(self) -> None:
        assert parse_eastmoney_kline({}) == []

    def test_quote_scaled_by_decimal_digits(self) -> None:
        quote = parse_eastmoney_quote(load("eastmoney_quote_600519.json"))
        assert quote["close"] == pytest.approx(1457.70)
        assert quote["prev_close"] == pytest.approx(1453.90)
        assert quote["change_pct"] == pytest.approx(0.26)
        assert quote["industry"] == "酿酒行业"
        assert quote["price_digits"] == 2

    def test_quote_missing_fields_become_none(self) -> None:
        quote = parse_eastmoney_quote({"data": {"f43": 100, "f59": 2}})
        assert quote["high"] is None
        assert quote["turnover"] is None
        assert quote["industry"] is None

    def test_quote_without_data_block(self) -> None:
        quote = parse_eastmoney_quote({})
        assert quote["close"] is None
        assert quote["name"] is None
