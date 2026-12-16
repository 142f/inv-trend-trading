"""Leaf factory for the default daily HTML renderer.

This module exists so the filesystem artifact adapter can obtain the default
presentation implementation without importing the artifact writer, which would
form an import-time cycle between composition.py and artifact_publisher.py.

Only this module is allowed to depend on inv_trend.observability.daily; it is
the single registered adapters -> observability seam.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from inv_trend.observability.daily import DailyReportRendererAdapter

if TYPE_CHECKING:
    from inv_trend.ports.daily import DailyReportRendererPort

__all__ = ["create_daily_report_renderer"]


def create_daily_report_renderer() -> "DailyReportRendererPort":
    """Build the standard presentation adapter at the outer composition edge."""

    return DailyReportRendererAdapter()
