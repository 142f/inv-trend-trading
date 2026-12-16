"""Unit tests for freshness, trend/value and portfolio indicator math."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from inv_trend.data.freshness import StaleDataError, bar_freshness, ensure_fresh, freshness_report
from inv_trend.data.indicators import portfolio_metrics, trend_metrics, value_metrics


def _bars(count: int, start: float = 100.0, step: float = 1.0):
    rows = []
    for index in range(count):
        close = start + index * step
        rows.append({"date": f"2026-{1 + index // 28:02d}-{1 + index % 28:02d}",
                     "open": close - 0.5, "high": close + 0.5, "low": close - 1.0,
                     "close": close, "volume": 1000 + index})
    return rows


def test_trend_metrics_computes_ma_momentum_and_breakout():
    metrics = trend_metrics(_bars(250))
    assert metrics["bar_count"] == 250
    assert metrics["warmup_ok"] is True
    assert metrics["close"] == pytest.approx(349.0)
    assert metrics["sma_20"] == pytest.approx(339.5)
    assert metrics["sma_200"] == pytest.approx(249.5)
    assert metrics["momentum_20_pct"] == pytest.approx((349 / 329 - 1) * 100)
    assert metrics["trend_score"] == 100.0
    assert metrics["breakout_20"] is True
    assert metrics["above_sma_200"] is True
    assert metrics["missing"] == []


def test_trend_metrics_never_fabricates_missing_warmup():
    metrics = trend_metrics(_bars(30))
    assert metrics["warmup_ok"] is False
    assert metrics["sma_200"] is None
    assert metrics["momentum_120_pct"] is None
    assert "sma_200" in metrics["missing"]


def test_trend_metrics_returns_empty_contract_without_bars():
    metrics = trend_metrics([])
    assert metrics["bar_count"] == 0
    assert metrics["trend_score"] is None


def test_value_metrics_is_explicit_when_fundamentals_are_missing():
    metrics = value_metrics(None)
    assert metrics["status"] == "unavailable"
    assert metrics["margin_of_safety_pct"] is None
    assert metrics["missing"] == ["fundamentals"]


def test_value_metrics_computes_margin_of_safety_from_owner_earnings():
    metrics = value_metrics(
        {"eps": 5.0, "fcf_per_share": 5.0, "dividend_per_share": 2.0,
         "book_value_per_share": 25.0},
        price=100.0, discount_rate=0.10, growth_rate=0.03,
    )
    assert metrics["status"] == "complete"
    assert metrics["valuation"]["pe"] == pytest.approx(20.0)
    assert metrics["valuation"]["pb"] == pytest.approx(4.0)
    assert metrics["earnings_yield_pct"] == pytest.approx(5.0)
    assert metrics["fcf_yield_pct"] == pytest.approx(5.0)
    assert metrics["dividend_yield_pct"] == pytest.approx(2.0)
    assert metrics["intrinsic_value"] == pytest.approx(5.0 * 1.03 / 0.07)
    assert metrics["margin_of_safety_pct"] < 0


def test_portfolio_metrics_weights_breadth_and_concentration():
    rows = [
        {"weight": 0.5, "momentum_60_pct": 10.0, "volatility_20_pct": 20.0,
         "above_sma_200": True, "trend_score": 80.0},
        {"weight": 0.5, "momentum_60_pct": 0.0, "volatility_20_pct": 10.0,
         "above_sma_200": False, "trend_score": 40.0},
    ]
    metrics = portfolio_metrics(rows)
    assert metrics["count"] == 2
    assert metrics["hhi"] == pytest.approx(0.5)
    assert metrics["effective_n"] == pytest.approx(2.0)
    assert metrics["breadth_above_sma_200_pct"] == pytest.approx(50.0)
    assert metrics["weighted_momentum_60_pct"] == pytest.approx(5.0)
    assert metrics["average_trend_score"] == pytest.approx(60.0)


def test_freshness_rejects_stale_and_missing_timestamps():
    now = datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc)
    stale = freshness_report("2026-11-18T00:00:00Z", now=now, max_age_hours=36)
    assert stale["status"] == "stale"
    assert stale["fresh"] is False
    with pytest.raises(StaleDataError):
        ensure_fresh(stale)
    fresh = freshness_report("2026-11-19T12:00:00Z", now=now, max_age_hours=36)
    assert fresh["fresh"] is True
    assert ensure_fresh(fresh) is fresh
    missing = freshness_report(None, now=now)
    assert missing["status"] == "missing_timestamp"


def test_bar_freshness_accepts_epoch_millis_and_date_strings():
    now = datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc)
    epoch = int(datetime(2026, 11, 19, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert bar_freshness([[str(epoch), "1", "1", "1", "1", "1"]], now=now)["fresh"] is True
    assert bar_freshness([{"date": "2026-11-01"}], now=now)["fresh"] is False
