"""Contract tests for source adapters and fallback validation."""

from __future__ import annotations

from inv_trend.data.source_adapters import fetch_with_fallback, validate_rows


class Adapter:
    def __init__(self, name, rows=None, error=None):
        self.name = name
        self.rows = rows or []
        self.error = error

    def fetch(self, keys):
        if self.error:
            raise RuntimeError(self.error)
        return self.rows


def test_primary_failure_falls_back_and_flags_degraded():
    primary = Adapter("primary", error="timeout")
    backup = Adapter("backup", [{"symbol": "AAPL", "close": 100.0}])
    result = fetch_with_fallback([primary, backup], ["AAPL"])
    assert result["ok"] is True
    assert result["adapter"] == "backup"
    assert result["degraded"] is True
    assert result["attempts"][0]["error"] == "timeout"


def test_empty_or_invalid_primary_is_rejected_before_use():
    primary = Adapter("primary", [{"symbol": "AAPL", "close": None}])
    backup = Adapter("backup", [{"symbol": "AAPL", "close": 100.0}])
    result = fetch_with_fallback([primary, backup], ["AAPL"])
    assert result["ok"] is True
    assert result["adapter"] == "backup"
    assert "row[0].close 缺失" in result["attempts"][0]["problems"]


def test_all_sources_fail_returns_gap_not_zero():
    result = fetch_with_fallback([Adapter("a", error="dns"), Adapter("b", [])], ["AAPL"])
    assert result["ok"] is False
    assert result["rows"] == []
    assert result["reason"]


def test_validator_catches_duplicate_and_non_positive_prices():
    rows = [{"symbol": "AAPL", "close": 100.0}, {"symbol": "AAPL", "close": -1.0}]
    problems = validate_rows(rows)
    assert any("重复" in item for item in problems)
    assert any("非正" in item for item in problems)
