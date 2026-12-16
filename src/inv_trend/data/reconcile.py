"""Sampling reconciliation between a primary and a backup market-data frame.

The report is the audit artifact promised by the data-source contract: it says
how many bars were compared, the worst deviation, and every row that failed a
tolerance or existed on only one side.  It performs no IO so it can be reused by
the CLI, by tests and by a scheduled job.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .processing import compare_sources

DEFAULT_TOLERANCE_BPS = 5.0
DEFAULT_VOLUME_TOLERANCE_PCT = 0.5


def reconcile(
    primary: pd.DataFrame,
    secondary: pd.DataFrame,
    *,
    tolerance_bps: float = DEFAULT_TOLERANCE_BPS,
    volume_tolerance_pct: float = DEFAULT_VOLUME_TOLERANCE_PCT,
) -> dict[str, Any]:
    """Compare two timezone-aware close (and optional volume) series."""

    if tolerance_bps <= 0:
        raise ValueError("tolerance_bps must be positive")
    if volume_tolerance_pct < 0:
        raise ValueError("volume_tolerance_pct must be non-negative")

    compared = compare_sources(primary, secondary)
    primary_stamps = set(pd.to_datetime(primary["timestamp"], utc=True))
    secondary_stamps = set(pd.to_datetime(secondary["timestamp"], utc=True))
    missing_in_secondary = sorted(primary_stamps - secondary_stamps)
    missing_in_primary = sorted(secondary_stamps - primary_stamps)

    price_failures = compared[compared["deviation_bps"] > tolerance_bps]
    volume_failures = pd.DataFrame()
    if {"volume"} <= set(primary) and {"volume"} <= set(secondary):
        left = primary[["timestamp", "volume"]].rename(columns={"volume": "primary_volume"})
        right = secondary[["timestamp", "volume"]].rename(columns={"volume": "secondary_volume"})
        left["timestamp"] = pd.to_datetime(left["timestamp"], utc=True)
        right["timestamp"] = pd.to_datetime(right["timestamp"], utc=True)
        merged = left.merge(right, on="timestamp", how="inner")
        merged = merged.dropna(subset=["primary_volume", "secondary_volume"])
        merged["volume_deviation_pct"] = (
            (merged["primary_volume"] - merged["secondary_volume"]).abs()
            / merged[["primary_volume", "secondary_volume"]].mean(axis=1).replace(0.0, pd.NA)
        ) * 100.0
        merged["volume_deviation_pct"] = pd.to_numeric(
            merged["volume_deviation_pct"], errors="coerce"
        )
        volume_failures = merged[
            merged["volume_deviation_pct"].fillna(0.0) > volume_tolerance_pct
        ]

    def _rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
        if frame.empty:
            return []
        return [
            {"timestamp": pd.Timestamp(row["timestamp"]).isoformat(), **_numbers(row)}
            for row in frame.to_dict("records")
        ]

    passed = (
        not compared.empty
        and price_failures.empty
        and volume_failures.empty
        and not missing_in_secondary
        and not missing_in_primary
    )
    return {
        "compared_rows": int(len(compared)),
        "max_deviation_bps": (
            round(float(compared["deviation_bps"].max()), 2) if not compared.empty else None
        ),
        "tolerance_bps": float(tolerance_bps),
        "volume_tolerance_pct": float(volume_tolerance_pct),
        "price_failures": _rows(price_failures),
        "volume_failures": _rows(volume_failures),
        "missing_in_secondary": [stamp.isoformat() for stamp in missing_in_secondary],
        "missing_in_primary": [stamp.isoformat() for stamp in missing_in_primary],
        "passed": bool(passed),
    }


def _numbers(row: dict[str, Any]) -> dict[str, Any]:
    """Keep only finite numeric detail columns in the failure payload."""

    payload: dict[str, Any] = {}
    for key, value in row.items():
        if key == "timestamp":
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if pd.notna(number):
            payload[key] = round(number, 6)
    return payload
