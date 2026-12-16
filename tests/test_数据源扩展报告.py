"""Integration contract: the extension report is reproducible from local snapshots."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "数据源扩展_v1.py"


@pytest.mark.skipif(
    not (ROOT / "artifacts" / "okx_trafi" / "latest.json").is_file()
    or not (ROOT / "artifacts" / "fundamentals" / "latest.json").is_file(),
    reason="TradFi or fundamentals snapshot not refreshed",
)
def test_report_script_writes_json_and_csv(tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--now", "2026-11-20T19:00:00+08:00"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema"] == "data_source_extension/v1"
    assert payload["phase3_freshness"]["okx_trafi"]["fresh"] is True
    assert all(item["fresh"] is True for item in payload["phase3_freshness"].values())
    counts = payload["phase1_overlap"]["counts"]
    assert counts["symbols"] == 44
    assert counts["unclassified"] == 0
    assert payload["phase4_value"]["status_counts"]["unavailable"] == 0
    assert payload["fundamentals"]["covered_us_primary"] == 15
    assert payload["phase4_us_extras"]["count"] == 15
    assert payload["phase4_us_extras"]["earnings_ok"] >= 11
    assert payload["phase4_us_extras"]["prepost_ok"] == 15
    assert payload["data_validation"] == {"us_quotes": [], "tradfi_rows": []}
    assert (out.parent / "美股重叠处理表_v1.csv").is_file()
    assert (out.parent / "加密Top20清单_v1.csv").is_file()
