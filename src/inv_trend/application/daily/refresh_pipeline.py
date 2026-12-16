"""Daily refresh orchestration: snapshot -> indicators, fail-fast with an audit log.

The repo ships the individual steps but no scheduler, so a partial refresh used to
be indistinguishable from a full one.  This module owns the order, the stop-on-
failure rule and the per-run log that a cron/systemd unit can check.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

Runner = Callable[[Sequence[str]], int]


@dataclass(frozen=True)
class RefreshStep:
    """One executable step; a required step stops the run when it fails."""

    name: str
    argv: tuple[str, ...]
    required: bool = True


def plan_steps(python: str | None = None) -> tuple[RefreshStep, ...]:
    interpreter = python or sys.executable
    return (
        RefreshStep("market_snapshot", (interpreter, "scripts/update_market_snapshot.py")),
        RefreshStep("us_indicators", (interpreter, "scripts/美股前100指标.py")),
    )


def _subprocess_runner(argv: Sequence[str]) -> int:
    completed = subprocess.run(list(argv), check=False)
    return int(completed.returncode)


def run_steps(
    steps: Sequence[RefreshStep],
    *,
    runner: Runner | None = None,
    log_path: str | Path | None = None,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Execute steps in order; the first required failure stops the run."""

    if not steps:
        raise ValueError("at least one refresh step is required")
    run = runner or _subprocess_runner
    now = clock or (lambda: datetime.now(timezone.utc))
    records: list[dict[str, Any]] = []
    ok = True
    for step in steps:
        started = time.monotonic()
        status = "ok"
        returncode: int | None = None
        error = ""
        try:
            returncode = int(run(step.argv))
        except Exception as exc:  # noqa: BLE001 - record any runner failure, never abort
            status = "error"
            error = f"{type(exc).__name__}: {exc}"
        else:
            if returncode != 0:
                status = "failed"
        records.append(
            {
                "name": step.name,
                "argv": list(step.argv),
                "status": status,
                "returncode": returncode,
                "error": error,
                "seconds": round(time.monotonic() - started, 3),
            }
        )
        if status != "ok" and step.required:
            ok = False
            break
    payload = {
        "schema": "refresh_run/v1",
        "started_at": now().isoformat(timespec="seconds"),
        "ok": ok,
        "steps": records,
        "failed_step": next((r["name"] for r in records if r["status"] != "ok"), None),
    }
    if log_path is not None:
        target = Path(log_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
