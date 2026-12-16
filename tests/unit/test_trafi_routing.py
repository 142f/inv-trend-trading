"""Contract tests for the US-primary / TradFi routing layer."""

from __future__ import annotations

from datetime import datetime, timezone

from inv_trend.data.trafi_routing import (
    build_overlap_table,
    price_band_check,
    route_row,
    select_price,
    tradfi_availability,
    us_session_state,
)


def _row(market_type="us_equity_perp", *, code="NVDA", spot="NVDA", last=100.0):
    return {
        "inst_id": code + ("-USD_UM_XPERP-310613" if "future" in market_type else "-USDT-SWAP"),
        "code": code,
        "symbol": code,
        "spot_symbol": spot,
        "market_type": market_type,
        "last": last,
    }


def test_covered_us_symbol_uses_us_primary_and_tradfi_only_as_overlay():
    decision = route_row(_row(), {"NVDA", "AAPL"})
    assert decision["route"] == "us_primary"
    assert decision["decision"] == "美股主源 + TradFi叠加"
    assert decision["primary_source"] == "yahoo_chart"
    assert decision["tradfi_usage"] == "non_us_session_reference"
    assert decision["tradfi_price_characteristics"]["is_real_share"] is False
    assert decision["tradfi_price_characteristics"]["price_band_pct"] == 10.0


def test_uncovered_us_symbol_falls_back_to_tradfi_only():
    decision = route_row(_row(code="NFLX", spot="NFLX"), {"NVDA"})
    assert decision["route"] == "tradfi_only"
    assert decision["primary_source"] == "okx_tradfi"
    assert "不含股息/投票权" in decision["reason"]


def test_index_and_crypto_routes_are_explicit():
    index = route_row(_row("us_index_perp", code="US500", spot=None), {"NVDA"})
    assert index["route"] == "tradfi_only"
    assert index["tradfi_usage"] == "price_reference"
    crypto = route_row(_row("crypto_perp", code="BTC", spot=None), {"NVDA"})
    assert crypto["route"] == "crypto_top"
    assert crypto["primary_source"] == "okx"
    commodity = route_row(_row("commodity_perp", code="XAU", spot=None), {"NVDA"})
    assert commodity["route"] == "tradfi_only"
    assert "商品" in commodity["reason"]
    assert select_price(_row("commodity_perp", code="XAU", spot=None))["price_source"] == "okx_tradfi"


def test_us_region_blocks_tradfi_and_degrades_only_tradfi_rows():
    assert tradfi_availability("US")["available"] is False
    assert "不可用" in tradfi_availability("US")["reason"]
    degraded = route_row(_row(code="NFLX", spot="NFLX"), set(), tradfi_available=False)
    assert degraded["degraded"] is True
    assert degraded["primary_source"] is None
    unaffected = route_row(_row(), {"NVDA"}, tradfi_available=False)
    assert unaffected["route"] == "us_primary"
    assert unaffected["degraded"] is False


def test_overlap_table_dedupes_contracts_per_underlying():
    rows = [
        _row("us_equity_perp", code="NVDA", spot="NVDA"),
        _row("us_equity_future", code="NVDA", spot="NVDA"),
        _row("us_etf_perp", code="SPY", spot="SPY"),
        _row("us_index_perp", code="US500", spot=None),
        _row("crypto_perp", code="BTC", spot=None),
    ]
    table = build_overlap_table(rows, {"NVDA", "SPY"})
    assert table["counts"] == {"us_primary": 2, "tradfi_only": 1, "crypto_top": 1,
                               "unclassified": 0, "symbols": 4}
    nvda = next(item for item in table["rows"] if item["symbol"] == "NVDA")
    assert len(nvda["inst_ids"]) == 2
    assert nvda["decision"] == "美股主源 + TradFi叠加"


def test_us_session_state_uses_new_york_regular_hours():
    assert us_session_state(datetime(2026, 11, 17, 15, 0, tzinfo=timezone.utc))["is_open"] is True
    assert us_session_state(datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc))["is_open"] is False
    assert us_session_state(datetime(2026, 11, 17, 22, 0, tzinfo=timezone.utc))["is_open"] is False


def test_price_band_flags_breach_instead_of_clamping():
    inside = price_band_check(104.0, 100.0)
    assert inside["within_band"] is True
    outside = price_band_check(120.0, 100.0)
    assert outside["within_band"] is False
    assert outside["usable_for_signal"] is False
    assert "超出" in outside["reason"]
    assert price_band_check(None, 100.0)["usable_for_signal"] is False


def test_select_price_prefers_spot_during_us_session_and_contract_off_session():
    row = _row(last=104.0)
    open_now = datetime(2026, 11, 17, 15, 0, tzinfo=timezone.utc)
    opened = select_price(row, spot={"close": 100.0}, now=open_now)
    assert opened["price"] == 100.0
    assert opened["price_source"] == "us_stock_primary"
    assert opened["used_contract"] is False

    closed_now = datetime(2026, 11, 17, 23, 0, tzinfo=timezone.utc)
    closed = select_price(row, spot={"close": 100.0}, now=closed_now)
    assert closed["price"] == 104.0
    assert closed["price_source"] == "okx_tradfi"
    assert closed["used_contract"] is True


def test_select_price_rejects_out_of_band_contract_and_keeps_last_close():
    row = _row(last=130.0)
    closed_now = datetime(2026, 11, 17, 23, 0, tzinfo=timezone.utc)
    selected = select_price(row, spot={"close": 100.0}, now=closed_now)
    assert selected["price"] == 100.0
    assert selected["price_source"] == "us_stock_primary_last_close"
    assert selected["band_breach"] is True
