"""Compatibility import path for the D1 daily-market-scan facade.

The implementation now lives in :mod:`inv_trend.application.daily.legacy_service`
(moved so the legacy runtime adapter no longer has to import this module back,
which removed the last raw import cycle).  This module keeps the established
``inv_trend.application.daily_pipeline`` import path for callers and tests.
"""

from __future__ import annotations

from .daily.legacy_service import DailyMarketScanService
from .daily.run_contract import DEFAULT_BOOTSTRAP_DAYS, DailyMarketScanResult

__all__ = ["DEFAULT_BOOTSTRAP_DAYS", "DailyMarketScanResult", "DailyMarketScanService"]
