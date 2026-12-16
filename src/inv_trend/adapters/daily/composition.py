"""Concrete composition for D1 artifact publication.

This is the intentionally narrow place where the filesystem artifact adapter
is paired with the observability HTML adapter.  artifact_publisher itself
only knows the renderer port, so tests and alternate deployments may inject a
different presentation implementation without changing artifact semantics.

The default renderer factory now lives in renderer_factory.py so that this
module and artifact_publisher.py depend on a leaf instead of on each other.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .artifact_publisher import DailyRunArtifactWriter
from .renderer_factory import create_daily_report_renderer

if TYPE_CHECKING:
    from inv_trend.ports.daily import DailyReportRendererPort

__all__ = ["create_daily_report_renderer", "create_daily_run_artifact_writer"]


def create_daily_run_artifact_writer(
    artifact_root: str | Path,
    *,
    signal_log_root: str | Path,
    renderer: "DailyReportRendererPort | None" = None,
) -> DailyRunArtifactWriter:
    """Build the legacy-compatible filesystem publisher with HTML support."""

    return DailyRunArtifactWriter(
        artifact_root,
        signal_log_root=signal_log_root,
        renderer=renderer or create_daily_report_renderer(),
    )
