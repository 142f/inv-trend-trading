"""Compatibility composition for callers that still construct DailyWorkflow.

The workflow itself depends only on its ports.  This tiny boundary keeps the
historical, eager DailyMarketScanService construction path available for
in-process callers while the CLI uses the deferred stage runtime instead.

create_legacy_runtime resolves lazily (PEP 562).  The factory itself now lives
next to LegacyDailyRuntimeAdapter; importing it here eagerly would close the
workflow -> compatibility -> legacy_runtime_adapter -> workflow import cycle.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

# Provided lazily by __getattr__ below, so static analysis cannot see the name.
__all__ = ["create_legacy_runtime"]  # noqa: F822


def __getattr__(name: str) -> Any:
    if name != "create_legacy_runtime":
        raise AttributeError(f"module ${__name__!r} has no attribute ${name!r}")
    return getattr(
        import_module("inv_trend.application.daily.legacy_runtime_adapter"),
        "create_legacy_runtime",
    )
