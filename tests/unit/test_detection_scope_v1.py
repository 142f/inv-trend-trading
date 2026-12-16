"""Detection-scope contract and breadth/temperature correctness (Round 2)."""

from __future__ import annotations

import pandas as pd
import pytest

from inv_trend.application.market_panels.市场聚合 import aggregate_market
from inv_trend.data.config import load_instruments
from inv_trend.data.models import InstrumentConfig
from inv_trend.data.processing import normalize_bars

GICS = {
    "10": ("XLE", "Energy"),
    "15": ("XLB", "Materials"),
    "20": ("XLI", "Industrials"),
    "25": ("XLY", "Consumer Discretionary"),
    "30": ("XLP", "Consumer Staples"),
    "35": ("XLV", "Health Care"),
    "40": ("XLF", "Financials"),
    "45": ("XLK", "Information Technology"),
    "50": ("XLC", "Communication Services"),
    "55": ("XLU", "Utilities"),
    "60": ("XLRE", "Real Estate"),
}


def _row(close=None, sma20=None, ema55=None, macd=None, adx=None, rel=None,
         grade="NONE", direction=None, breakouts=None, vol_state="normal") -> dict:
    return {
        "close": close,
        "sma": {"20": sma20},
        "ema": {"55": ema55},
        "macd": macd,
        "adx": adx,
        "relative_volume": rel,
        "decision": {
            "rating": {"grade": grade, "direction": direction},
            "volatility": {"state": vol_state},
            "breakouts": breakouts or [],
        },
    }


def test_sector_scope_covers_all_eleven_gics_sectors():
    instruments = load_instruments()
    for code, (symbol, name) in GICS.items():
        config = instruments[symbol]
        assert config.role == "sector"
        assert config.gics_code == code
        assert config.gics_sector == name
        assert config.instrument_type == "etf"
        assert config.session_timezone == "America/New_York"
        assert config.adjustment_method == "provider_adjusted_close"
        assert config.cross_validation_sources, "sector scope needs a reconciliation source"


def test_index_scope_uses_tradeable_proxies_and_declares_the_benchmark():
    instruments = load_instruments()
    expected = {
        "DIA": "dow_jones_industrial_average",
        "SPY": "sp500",
        "ONEQ": "nasdaq_composite",
    }
    for symbol, benchmark in expected.items():
        config = instruments[symbol]
        assert config.role == "index"
        assert config.benchmark_role == benchmark
        assert config.instrument_type == "etf"
        assert not config.source_symbol.startswith("^")
    assert instruments["QQQ"].role == "index_secondary"
    assert instruments["QQQ"].benchmark_role == "nasdaq_100"


def test_cash_index_and_mislabelled_benchmark_are_rejected():
    base = dict(
        symbol="^DJI", source_symbol="^DJI", asset_class="equity", market="xnys",
        instrument_type="etf", quote_currency="USD", timezone="America/New_York",
        session="regular", primary_source="yahoo_chart",
    )
    with pytest.raises(ValueError, match="tradeable ETF proxy"):
        InstrumentConfig(role="index", benchmark_role="dow_jones", **base)
    with pytest.raises(ValueError, match="benchmark_role"):
        InstrumentConfig(
            symbol="AAPL", source_symbol="AAPL", asset_class="equity", market="xnas",
            instrument_type="equity", quote_currency="USD", timezone="America/New_York",
            session="regular", primary_source="yahoo_chart", benchmark_role="sp500",
        )
    with pytest.raises(ValueError, match="unsupported instrument role"):
        InstrumentConfig(role="etf-ish", **{**base, "symbol": "XLE", "source_symbol": "XLE"})


def test_breadth_uses_each_metrics_own_valid_sample():
    rows = [
        _row(close=10.0, sma20=9.0, ema55=9.0, macd="多", adx=30.0),
        _row(close=8.0, sma20=9.0, ema55=9.0, macd="空"),
        _row(close=9.0, sma20=None, ema55=None, macd=None, adx=None),
    ]
    market = aggregate_market(rows, as_of="2026-11-05", generated_at="x", data_health={})
    breadth = market["breadth"]
    assert breadth["above_sma20_pct"] == 50.0  # 1 of 2 valid rows, not 1 of 3
    assert breadth["macd_long_pct"] == 50.0
    assert breadth["adx_strong_pct"] == 100.0  # 1 of 1 valid row
    assert breadth["samples"] == {"above_sma20": 2, "above_ema55": 2, "macd_long": 2, "adx_strong": 1}
    assert breadth["degraded"] is True


def test_temperature_balance_is_centred_and_bounded():
    def market_for(long_count: int, short_count: int) -> dict:
        rows = []
        for index in range(long_count):
            rows.append(_row(close=1.0, ema55=1.0, macd="多", breakouts=[
                {"period": 20, "direction": "long", "triggered": True, "distance_pct": -0.1},
            ]))
        for index in range(short_count):
            rows.append(_row(close=1.0, ema55=2.0, macd="空", breakouts=[
                {"period": 20, "direction": "short", "triggered": True, "distance_pct": -0.1},
            ]))
        if not rows:
            rows = [_row(close=1.0, ema55=1.0, macd="多")]
        return aggregate_market(rows, as_of="2026-11-05", generated_at="x", data_health={})

    assert market_for(0, 0)["breakout_balance_pct"] == 50.0
    assert market_for(4, 0)["breakout_balance_pct"] == 100.0
    assert market_for(0, 4)["breakout_balance_pct"] == 0.0
    assert market_for(1, 3)["breakout_balance_pct"] == 25.0
    for long_count, short_count in ((0, 0), (4, 0), (0, 4), (1, 3)):
        assert 0.0 <= market_for(long_count, short_count)["temperature_score"] <= 100.0


def test_missing_adjusted_close_is_flagged_instead_of_silently_used():
    instrument = InstrumentConfig(
        symbol="XLE", source_symbol="XLE", asset_class="equity", market="xnys",
        instrument_type="etf", quote_currency="USD", timezone="America/New_York",
        session_timezone="America/New_York", session="regular", primary_source="yahoo_chart",
        adjustment_method="provider_adjusted_close",
    )
    stamps = pd.to_datetime(["2024-01-02 21:00", "2024-01-03 21:00"], utc=True)
    frame = pd.DataFrame({
        "timestamp": stamps,
        "open": [10.0, 10.2], "high": [10.5, 10.6], "low": [9.9, 10.1],
        "close": [10.3, 10.5], "volume": [1000.0, 1100.0],
    })
    result = normalize_bars(frame, instrument, "D1", "yahoo_chart")
    assert result.clean["quality_flags"].str.contains("adjustment_missing").all()
    with_adj = frame.assign(adjusted_close=[10.0, 10.2])
    clean = normalize_bars(with_adj, instrument, "D1", "yahoo_chart").clean
    assert not clean["quality_flags"].str.contains("adjustment_missing").any()
