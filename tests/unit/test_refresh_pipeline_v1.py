from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from inv_trend.application.daily.refresh_pipeline import (
    RefreshStep,
    plan_steps,
    run_steps,
)

CLOCK = lambda: datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def test_plan_runs_snapshot_before_indicators() -> None:
    steps = plan_steps(python="python")
    assert [step.name for step in steps] == ["market_snapshot", "us_indicators"]
    assert all(step.argv[0] == "python" for step in steps)


def test_all_steps_ok_writes_the_audit_log(tmp_path: Path) -> None:
    log = tmp_path / "refresh_log" / "2026-11-22.json"
    payload = run_steps(plan_steps(), runner=lambda argv: 0, log_path=log, clock=CLOCK)
    assert payload["ok"] is True
    assert [record["status"] for record in payload["steps"]] == ["ok", "ok"]
    on_disk = json.loads(log.read_text(encoding="utf-8"))
    assert on_disk["schema"] == "refresh_run/v1"
    assert on_disk["failed_step"] is None


def test_first_failure_stops_the_run(tmp_path: Path) -> None:
    steps = plan_steps() + (RefreshStep("publish", ("python", "publish.py")),)
    calls: list[str] = []

    def runner(argv):
        calls.append(argv[1])
        return 1 if argv[1].endswith("美股前100指标.py") else 0

    payload = run_steps(steps, runner=runner, log_path=tmp_path / "log.json", clock=CLOCK)
    assert payload["ok"] is False
    assert payload["failed_step"] == "us_indicators"
    assert len(payload["steps"]) == 2
    assert calls == ["scripts/update_market_snapshot.py", "scripts/美股前100指标.py"]


def test_runner_exception_is_recorded_not_raised() -> None:
    def boom(argv):
        raise OSError("no such file")

    payload = run_steps(plan_steps()[:1], runner=boom, clock=CLOCK)
    assert payload["ok"] is False
    assert payload["steps"][0]["status"] == "error"
    assert "no such file" in payload["steps"][0]["error"]


def test_empty_plan_is_rejected() -> None:
    with pytest.raises(ValueError):
        run_steps((), runner=lambda argv: 0)
