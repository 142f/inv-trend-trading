from __future__ import annotations

from datetime import datetime, timezone

from inv_trend.data.indicators import valuation_block

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
FRESH = "2026-11-21T00:00:00+00:00"
STALE = "2026-11-01T00:00:00+00:00"
FUNDAMENTALS = {
    "eps": 5.0,
    "fcf_per_share": 4.0,
    "dividend_per_share": 1.0,
    "book_value_per_share": 20.0,
}


def test_missing_fundamentals_are_explained() -> None:
    block = valuation_block(None, price=100.0, now=NOW)
    assert block["usable"] is False
    assert block["status"] == "unavailable"
    assert block["valuation"] is None
    assert "fundamentals" in block["missing"]
    assert block["freshness"]["fresh"] is False


def test_fresh_complete_fundamentals_are_usable() -> None:
    block = valuation_block(FUNDAMENTALS, price=100.0, generated_at=FRESH, now=NOW)
    assert block["usable"] is True
    assert block["status"] == "complete"
    assert block["valuation"]["pe"] == 20.0
    assert block["valuation"]["pb"] == 5.0
    assert block["earnings_yield_pct"] == 5.0
    assert block["intrinsic_value"] is not None


def test_stale_artifact_cannot_be_used() -> None:
    block = valuation_block(FUNDAMENTALS, price=100.0, generated_at=STALE, now=NOW)
    assert block["usable"] is False
    assert block["freshness"]["status"] == "stale"
    assert "时效" in block["reason"]


def test_partial_fundamentals_keep_missing_list() -> None:
    block = valuation_block({"eps": 5.0}, price=100.0, generated_at=FRESH, now=NOW)
    assert block["status"] == "partial"
    assert "fcf_per_share" in block["missing"]
