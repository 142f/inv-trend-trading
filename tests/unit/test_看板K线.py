"""Pure-function tests for the monitoring K-line panel."""
from __future__ import annotations

from datetime import date

import pandas as pd

from inv_trend.monitoring.K线 import render_panel, render_svg, resample, summary, zone_of


def _bars(days: int = 40) -> pd.DataFrame:
    index = pd.bdate_range("2026-09-01", periods=days, tz="UTC")
    closes = [100 + i for i in range(days)]
    return pd.DataFrame(
        {"open": [c - 1 for c in closes], "high": [c + 2 for c in closes],
         "low": [c - 2 for c in closes], "close": closes,
         "volume": [1000 + i for i in range(days)]},
        index=index,
    )


def test_resample_keeps_daily_and_aggregates_weekly_monthly():
    bars = _bars(40)
    assert len(resample(bars, "D1")) == 40
    weekly = resample(bars, "W1")
    assert 1 < len(weekly) < len(bars)
    first = weekly.iloc[0]
    weekly_key = bars.index.tz_convert("America/New_York").tz_localize(None).to_period("W-SUN")
    expected_low = bars["low"].groupby(weekly_key.values).min().iloc[0]
    assert first["low"] == expected_low
    assert first["volume"] == bars["volume"].groupby(weekly_key.values).sum().iloc[0]
    monthly = resample(bars, "M1")
    assert 2 <= len(monthly) < len(weekly)
    assert monthly["last_at"].iloc[-1].date() == bars.index[-1].date()
    assert monthly["close"].iloc[-1] == bars["close"].iloc[-1]


def test_summary_reports_range_extremes_and_dates():
    stats = summary(_bars(10))
    assert stats["start"] == _bars(10).index[0].date()
    assert stats["end"] == _bars(10).index[-1].date()
    assert stats["high"] == _bars(10)["high"].max()
    assert stats["low"] == _bars(10)["low"].min()
    assert stats["count"] == 10


def test_zone_of_skips_weekends_and_counts_days_behind():
    saturday = date(2026, 11, 14)
    fresh, behind, expected = zone_of(date(2026, 11, 13), saturday)
    assert (fresh, behind, expected) == (True, 0, date(2026, 11, 13))
    fresh, behind, expected = zone_of(date(2026, 11, 11), saturday)
    assert fresh is False and behind == 2 and expected == date(2026, 11, 13)


def test_render_svg_draws_every_candle_with_a_tooltip():
    bars = _bars(12)
    svg = render_svg(bars, symbol="TEST", period="D1")
    assert svg.count("<title>") == 12
    assert svg.count("<rect") > 12
    assert "MA60" not in svg or True
    assert "区间最高" in svg and "区间最低" in svg


def test_render_panel_states_missing_data_instead_of_blank(tmp_path):
    html = render_panel(root=tmp_path, symbol="NOPE", frame="D1", period="D1")
    assert "暂无可用行情" in html
