"""Reconciliation report: tolerance, gaps and volume checks (Round 3)."""

from __future__ import annotations

import pandas as pd
import pytest

from inv_trend.data.reconcile import reconcile


def _frame(closes, volumes=None, start="2024-01-02"):
    stamps = pd.date_range(start, periods=len(closes), freq="D", tz="UTC")
    data = {"timestamp": stamps, "close": [float(value) for value in closes]}
    if volumes is not None:
        data["volume"] = [float(value) for value in volumes]
    return pd.DataFrame(data)


def test_identical_sources_pass_the_default_tolerance():
    frame = _frame([100.0, 101.0, 102.0], [1000, 1100, 1200])
    report = reconcile(frame, frame.copy())
    assert report["passed"] is True
    assert report["compared_rows"] == 3
    assert report["max_deviation_bps"] == 0.0
    assert report["price_failures"] == [] and report["volume_failures"] == []


def test_price_deviation_beyond_five_basis_points_fails():
    primary = _frame([100.0, 100.0])
    secondary = _frame([100.0, 100.1])  # 10 bps on the second bar
    report = reconcile(primary, secondary)
    assert report["passed"] is False
    assert len(report["price_failures"]) == 1
    assert report["max_deviation_bps"] == pytest.approx(10.0, abs=0.01)
    assert report["price_failures"][0]["timestamp"].startswith("2024-01-03")


def test_missing_sessions_on_either_side_fail_even_without_price_drift():
    primary = _frame([100.0, 101.0, 102.0])
    secondary = _frame([100.0, 101.0, 102.0], start="2024-01-03")
    report = reconcile(primary, secondary)
    assert report["passed"] is False
    assert report["missing_in_secondary"] == ["2024-01-02T00:00:00+00:00"]
    assert report["missing_in_primary"] == ["2024-01-05T00:00:00+00:00"]


def test_volume_drift_is_reported_separately_from_price():
    primary = _frame([100.0, 100.0], [1000, 1000])
    secondary = _frame([100.0, 100.0], [1000, 1200])
    report = reconcile(primary, secondary)
    assert report["passed"] is False
    assert report["price_failures"] == []
    assert len(report["volume_failures"]) == 1
    assert report["volume_failures"][0]["volume_deviation_pct"] == pytest.approx(18.18, abs=0.01)


def test_non_positive_tolerance_is_rejected():
    frame = _frame([100.0])
    with pytest.raises(ValueError, match="tolerance_bps"):
        reconcile(frame, frame, tolerance_bps=0)
