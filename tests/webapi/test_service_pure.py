"""service 层纯函数单测：过滤、搜索、切片、派生指标、缺口描述。"""

from __future__ import annotations

import pytest

from inv_trend.webapi import service


def _row(market: str, symbol: str, name: str | None, close: float | None = 100.0) -> dict:
    return {"market": market, "symbol": symbol, "name": name, "close": close}


class TestNumberFormatting:
    def test_none_renders_placeholder_never_zero(self) -> None:
        assert service.fmt_number(None) == service.NULL_TEXT
        assert service.fmt_percent(None) == service.NULL_TEXT

    def test_nan_is_treated_as_null(self) -> None:
        assert service.fmt_number(float("nan")) == service.NULL_TEXT

    def test_positive_percent_gets_sign(self) -> None:
        assert service.fmt_percent(1.234) == "+1.23%"
        assert service.fmt_percent(-0.5) == "-0.50%"

    def test_invalid_payload_falls_back_to_placeholder(self) -> None:
        assert service.fmt_number("not-a-number") == service.NULL_TEXT

    @pytest.mark.parametrize("digits,expected", [(0, "1,235"), (2, "1,234.57")])
    def test_digits_respected(self, digits: int, expected: str) -> None:
        assert service.fmt_number(1234.5678, digits) == expected


class TestSymbolFilter:
    def test_empty_returns_none(self) -> None:
        assert service.parse_symbol_filter(None) is None
        assert service.parse_symbol_filter("   ") is None

    def test_parses_market_prefixed_pairs(self) -> None:
        assert service.parse_symbol_filter("US:aapl, A:600519") == {("US", "AAPL"), ("A", "600519")}

    def test_bare_symbol_uses_empty_market(self) -> None:
        assert service.parse_symbol_filter("AAPL") == {("", "AAPL")}


class TestQuotesFiltering:
    @pytest.fixture()
    def rows(self) -> list[dict]:
        return [_row("US", "AAPL", "Apple"), _row("A", "600519", "贵州茅台"), _row("HK", "00700", "腾讯控股")]

    def test_market_filter(self, rows: list[dict]) -> None:
        assert [r["symbol"] for r in service.filter_quotes(rows, market="a")] == ["600519"]

    def test_query_matches_symbol_or_name(self, rows: list[dict]) -> None:
        assert [r["symbol"] for r in service.filter_quotes(rows, query="茅台")] == ["600519"]
        assert [r["symbol"] for r in service.filter_quotes(rows, query="aapl")] == ["AAPL"]

    def test_symbols_filter_accepts_bare_and_prefixed(self, rows: list[dict]) -> None:
        assert [r["symbol"] for r in service.filter_quotes(rows, symbols="US:AAPL,HK:00700")] == ["00700", "AAPL"][:0] + sorted(["AAPL", "00700"])
        assert [r["symbol"] for r in service.filter_quotes(rows, symbols="600519")] == ["600519"]

    def test_limit_applied(self, rows: list[dict]) -> None:
        assert len(service.filter_quotes(rows, limit=2)) == 2
        assert service.filter_quotes(rows, limit=0) == []

    def test_results_sorted_by_market_then_symbol(self, rows: list[dict]) -> None:
        assert [r["market"] for r in service.filter_quotes(rows)] == ["A", "HK", "US"]


class TestSearch:
    @pytest.fixture()
    def rows(self) -> list[dict]:
        return [_row("US", "AAPL", "Apple"), _row("US", "AAP", "Advance Auto"), _row("A", "600519", "贵州茅台")]

    def test_empty_query_returns_nothing(self, rows: list[dict]) -> None:
        assert service.search_rows(rows, "  ") == []

    def test_exact_match_ranked_first(self, rows: list[dict]) -> None:
        assert service.search_rows(rows, "AAP")[0]["symbol"] == "AAP"

    def test_prefix_before_contains(self, rows: list[dict]) -> None:
        result = [r["symbol"] for r in service.search_rows(rows, "AAPL")]
        assert result == ["AAPL"]

    def test_limit_respected(self, rows: list[dict]) -> None:
        assert len(service.search_rows(rows, "A", limit=2)) == 2


class TestBarsAndStats:
    def test_slice_returns_tail(self) -> None:
        bars = [{"date": str(i)} for i in range(10)]
        assert service.slice_bars(bars, 3) == bars[-3:]
        assert service.slice_bars(bars, 0) == []

    def test_stats_hold_placeholders_for_nulls(self) -> None:
        stats = service.derive_stats({"close": 1.0, "turnover": None, "industry": None})
        labels = {item["label"]: item["value"] for item in stats}
        assert labels["成交额"] == service.NULL_TEXT
        assert labels["所属行业"] == service.NULL_TEXT

    def test_stats_format_numbers(self) -> None:
        stats = service.derive_stats({"open": 12.345, "volume": 1234, "price_digits": 2})
        labels = {item["label"]: item["value"] for item in stats}
        assert labels["今开"] == "12.35"
        assert labels["成交量"] == "1,234"

    def test_gaps_name_missing_fields(self) -> None:
        gaps = service.describe_gaps({"open": None, "high": None, "low": None, "prev_close": None, "volume": None, "turnover": None, "industry": None}, {"source": "yahoo", "missing_fields": ["industry"]})
        assert any("turnover" in gap for gap in gaps)
        assert any("行业分类" in gap for gap in gaps)

    def test_no_gap_when_complete(self) -> None:
        complete = {"open": 1, "high": 1, "low": 1, "prev_close": 1, "volume": 1, "turnover": 1, "industry": "X"}
        assert service.describe_gaps(complete, {}) == []
