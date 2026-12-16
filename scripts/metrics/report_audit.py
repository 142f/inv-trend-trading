"""Audit a hand-written progress report against the machine artifacts.

The summary reports under the D drive are for humans; the JSON artifacts are machine
output. This script fails when the numbers a reader would trust have drifted.

Usage:
    python scripts/metrics/report_audit.py
    python scripts/metrics/report_audit.py --report D:/some_report.md
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = Path(r"D:\重构进度与待决事项_v20.md")


def _latest(pattern: str) -> Path:
    matches = sorted((REPO / "artifacts" / "metrics").glob(pattern), key=lambda p: p.stat().st_mtime)
    if not matches:
        raise SystemExit(f"missing artifact: artifacts/metrics/{pattern}")
    return matches[-1]


def _collected_cases() -> int:
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", "--no-header"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    for line in completed.stdout.splitlines():
        if " collected" in line:
            return int(line.split()[0])
    raise SystemExit("pytest --collect-only produced no count")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="report numbers vs artifacts")
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    if not report_path.is_file():
        raise SystemExit(f"report not found: {report_path}")
    report = report_path.read_text(encoding="utf-8")

    arch = json.loads(_latest("阶段7_终值_*.json").read_text(encoding="utf-8"))
    cov = json.loads(_latest("覆盖率_v*.json").read_text(encoding="utf-8"))
    expected = {
        "模块数": str(arch["totals"]["modules"]),
        "源码行数": f'{arch["totals"]["source_loc"]:,}',
        "U_pkg": f'{arch["reuse"]["utilisation_rate"] * 100:.2f}%',
        "R_pkg": f'{arch["reuse"]["reuse_rate"] * 100:.2f}%',
        "死代码": str(arch["reuse"]["dead_symbol_count"]),
        "覆盖率": f'{cov["totals"]["percent_covered"]:.2f}%',
        "覆盖率分子分母": f'{cov["totals"]["covered_lines"]:,}/{cov["totals"]["num_statements"]:,}',
        "用例": f"{_collected_cases():,}",
    }
    print("| 事实 | 产物值 | 报告是否一致 |")
    print("|---|---|---|")
    missing = []
    for label, value in expected.items():
        ok = value in report
        print(f"| {label} | {value} | {'一致' if ok else '**不一致**'} |")
        if not ok:
            missing.append(f"{label}={value}")
    if missing:
        print(chr(10) + "报告与产物不一致：" + "、".join(missing))
        return 1
    print(chr(10) + "报告与产物一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
