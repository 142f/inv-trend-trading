"""Legacy compatibility exports for daily artifact publication.

Concrete filesystem publication moved to inv_trend.adapters.daily.
This module remains only so existing callers can retain their historical
import path while composition roots migrate to ArtifactPublisherPort.

Exports resolve lazily (PEP 562): importing this module must not import the
publication module back, otherwise the two form an import-time cycle.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "DailyArtifactPublication": (
        "inv_trend.application.daily.artifact_publication",
        "DailyArtifactPublication",
    ),
    "DailyRunArtifactWriter": (
        "inv_trend.adapters.daily.artifact_publisher",
        "DailyRunArtifactWriter",
    ),
}

# Both names are provided lazily by __getattr__ below, so static analysis cannot see them.
__all__ = ["DailyArtifactPublication", "DailyRunArtifactWriter"]  # noqa: F822


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module ${__name__!r} has no attribute ${name!r}")
    module_name, attribute = target
    return getattr(import_module(module_name), attribute)
