from __future__ import annotations

from datetime import datetime, timezone

import pytest

from inv_trend.data.freshness import market_freshness

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def test_all_rows_inside_budget_are_fresh() -> None:
    rows = [
        {"symbol": "AAPL", "as_of": "2026-11-19"},
        {"symbol": "MSFT", "as_of": "2026-11-20"},
    ]
    report = market_freshness(rows, now=NOW, max_age_days=4)
    assert report["fresh"] is True
    assert report["stale_count"] == 0
    assert report["row_count"] == 2


def test_one_stale_row_blocks_the_whole_report() -> None:
    rows = [
        {"symbol": "AAPL", "as_of": "2026-11-19"},
        {"symbol": "OLD", "as_of": "2026-11-10"},
    ]
    report = market_freshness(rows, now=NOW, max_age_days=4)
    assert report["fresh"] is False
    assert report["stale_count"] == 1
    assert "OLD" in report["stale_symbols"]


def test_row_without_as_of_is_not_silently_fresh() -> None:
    report = market_freshness([{"symbol": "NODATE"}], now=NOW)
    assert report["fresh"] is False
    assert report["undated_symbols"] == ["NODATE"]


def test_empty_rows_are_not_fresh() -> None:
    assert market_freshness([], now=NOW)["fresh"] is False


def test_budget_must_be_positive() -> None:
    with pytest.raises(ValueError):
        market_freshness([], max_age_days=0)


def test_enforce_blocks_stale_live_runs() -> None:
    from inv_trend.data.freshness import StaleDataError, enforce_market_freshness

    report = {"fresh": False, "reason": "5 行超过 4 天预算"}
    with pytest.raises(StaleDataError):
        enforce_market_freshness(report)


def test_enforce_allows_replay_and_explicit_override() -> None:
    from inv_trend.data.freshness import enforce_market_freshness

    report = {"fresh": False, "reason": "stale"}
    assert enforce_market_freshness(report, replay=True) is report
    assert enforce_market_freshness(report, allow_stale=True) is report


def test_enforce_passes_fresh_report() -> None:
    from inv_trend.data.freshness import enforce_market_freshness

    report = {"fresh": True, "reason": "ok"}
    assert enforce_market_freshness(report) is report
