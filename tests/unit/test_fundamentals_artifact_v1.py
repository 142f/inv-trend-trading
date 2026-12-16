from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from inv_trend.data.fundamentals import load_artifact

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def test_missing_artifact_states_the_gap(tmp_path: Path) -> None:
    result = load_artifact(tmp_path / "latest.json", now=NOW)
    assert result["available"] is False
    assert result["by_symbol"] == {}
    assert "update_fundamentals_v1.py" in result["reason"]


def test_artifact_is_loaded_with_freshness(tmp_path: Path) -> None:
    path = tmp_path / "latest.json"
    path.write_text(
        json.dumps(
            {
                "schema": "fundamentals/v1",
                "generated_at_utc": "2026-11-21T00:00:00+00:00",
                "as_of": "2026-11-20",
                "rows": {"AAPL": {"eps": 6.1}},
                "gaps": [],
                "counts": {"requested": 1, "parsed": 1, "gaps": 0},
            }
        ),
        encoding="utf-8",
    )
    result = load_artifact(path, now=NOW)
    assert result["available"] is True
    assert result["by_symbol"]["AAPL"]["eps"] == 6.1
    assert result["meta"]["as_of"] == "2026-11-20"
    assert result["freshness"]["fresh"] is True


def test_unreadable_artifact_is_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "latest.json"
    path.write_text("{not json", encoding="utf-8")
    result = load_artifact(path, now=NOW)
    assert result["available"] is False
    assert "不可读" in result["reason"]
