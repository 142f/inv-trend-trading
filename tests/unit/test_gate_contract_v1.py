"""Contract: gate.py 与 architecture.py 的结构指标口径必须一致。

门禁初版按「每条越层边」计数（64），度量工具按「层对」去重（4）；两套实现漂移比没有
门禁更危险，所以用本测试钉住 gate 的复用口径与 architecture 报告相同。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
METRICS = REPO / "scripts" / "metrics"
if str(METRICS) not in sys.path:
    sys.path.insert(0, str(METRICS))

import gate  # noqa: E402


def test_gate_matches_architecture_metrics(tmp_path: Path) -> None:
    out = tmp_path / "arch.json"
    subprocess.run(
        [sys.executable, str(METRICS / "architecture.py"), "--json", str(out), "--quiet"],
        cwd=REPO, check=True, capture_output=True, text=True, encoding="utf-8",
    )
    report = json.loads(out.read_text(encoding="utf-8"))
    measured = gate.arch_metrics()
    assert measured["import_time_cycles"] == report["cycles"]["module_cycle_count"]
    assert measured["layering_violations"] == report["layering"]["violation_count"]
    # 分层违规按「层对」去重：不得退化成逐条越层边计数。
    pairs = {(row["from"], row["to"]) for row in report["layering"]["violations"]}
    assert measured["layering_violations"] == len(pairs)
