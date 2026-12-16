"""Check that the numbers quoted in the reports still match the saved artifacts.

Docs are written by hand at the end of each increment; artifacts are machine
output. This script fails when the two drift apart, which is exactly the kind of
error a reader cannot detect by reading.

Usage:
    python scripts/metrics/doc_consistency.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "重构v2"


def latest(*patterns: str, fallback: Path | None = None) -> Path:
    """Accept the current-round names first, then the archived 11-20 names."""

    for pattern in patterns:
        matches = sorted(
            REPO.joinpath("artifacts", "metrics").glob(pattern), key=lambda p: p.stat().st_mtime
        )
        if matches:
            return matches[-1]
    if fallback is not None and fallback.is_file():
        return fallback
    raise SystemExit(f"缺少产物: artifacts/metrics/{patterns[0]}")


def _current_report() -> str:
    """最新一轮整体报告；新增轮次报告后无需再改本脚本。"""

    reports = sorted(
        DOCS.glob("整体第*轮_报告_v1.md"), key=lambda path: path.stat().st_mtime
    )
    return reports[-1].name if reports else "整体第2轮_报告_v1.md"


def main() -> int:
    coverage = json.loads(latest(
        "覆盖率_v*.json", "覆盖率_*.json",
        fallback=REPO / ".tmp" / "metrics" / "coverage_gate.json",
    ).read_text(encoding="utf-8"))["totals"]
    coverage_pct = f"{coverage['percent_covered']:.1f}%"
    coverage_pct_precise = f"{coverage['percent_covered']:.2f}%"
    covered = f"{coverage['covered_lines']:,}"

    # 用例数以 pytest 真实收集数为准（分组/矩阵的 passed 求和会因批次重复计数而虚高）。
    collect = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", "--no-header"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    collected = re.search(r"(\d+) tests? collected", collect.stdout or "")
    groups_path = REPO / ".tmp" / "metrics" / "last_groups.json"
    if collected:
        passed = int(collected.group(1))
        source = "pytest --collect-only 收集数"
    elif groups_path.is_file():
        passed = json.loads(groups_path.read_text(encoding="utf-8"))["passed"]
        source = "分组覆盖运行"
        matrix = json.loads((REPO / ".tmp" / "metrics" / "test_matrix.json").read_text(encoding="utf-8"))
        passed = 0
        for row in matrix["results"]:
            found = re.search(r"(\d+) passed", row.get("summary", ""))
            if found:
                passed += int(found.group(1))
        source = "逐文件矩阵"
    print(f"用例计数来源: {source}")

    arch = json.loads(latest("阶段7_终值_*.json", "当前架构_*.json").read_text(encoding="utf-8"))
    cycles = arch["cycles"]["module_cycle_count"]
    layering = arch["layering"]["violation_count"]

    # 结构类事实也必须对账：模块数 / 行数 / U / R / 死代码
    if arch.get("reuse"):
        reuse = arch["reuse"]
        structural = [
            (f"{arch['totals']['modules']}", "模块数"),
            (f"{arch['totals']['source_loc']:,}", "源码行数"),
            (f"{reuse['utilisation_rate']*100:.2f}%", "U_pkg"),
            (f"{reuse['reuse_rate']*100:.2f}%", "R_pkg"),
            (f"{reuse['dead_symbol_count']}", "死代码符号"),
        ]
    else:
        structural = []

    current_report = _current_report()
    checks = [
        (current_report, coverage_pct, "覆盖率百分比"),
        (current_report, coverage_pct_precise, "覆盖率百分比（两位）"),
        (current_report, covered, "覆盖率分子"),
        (current_report, f"{passed:,}", "用例数"),
        (current_report, f"import 时环 {cycles}", "import 时环"),
        *[(current_report, value, label) for value, label in structural],
    ]
    if (DOCS / "指标对比_v1.md").is_file():
        checks += [
            ("指标对比_v1.md", coverage_pct, "覆盖率百分比"),
            ("指标对比_v1.md", f"{passed:,}", "用例数"),
        ]

    # 端口清单：ports/daily.py 里的每个协议都必须在清单文档里出现
    ports_src = (REPO / "src" / "inv_trend" / "ports" / "daily.py").read_text(encoding="utf-8")
    protocol_names = re.findall(r"^class (\w+)\(Protocol\)", ports_src, re.M)
    for name in protocol_names:
        checks.append(("端口清单_v1.md", name, f"协议 {name}"))

    # 公开面清单：CSV 行数必须等于当前死符号数，文档生成块必须引用同一数字
    csv_path = REPO / "artifacts" / "metrics" / "公开面收缩清单_20261120.csv"
    if csv_path.is_file() and arch.get("reuse"):
        rows = max(0, len(csv_path.read_text(encoding="utf-8").splitlines()) - 1)
        checks.append(
            ("公开面收缩清单_v1.md", f"共 **{rows}**", f"死符号清单行数 {rows}（CSV）")
        )

    failures = []
    print("| 文档 | 事实 | 值 | 结果 |")
    print("|---|---|---|---|")
    for name, needle, label in checks:
        text = (DOCS / name).read_text(encoding="utf-8")
        # 数字可能写成 2,018 或 2018，两种都接受
        ok = needle in text or needle.replace(",", "") in text
        if not ok:
            failures.append(f"{name}: 缺少 {label} = {needle}")
        print(f"| {name} | {label} | {needle} | {'一致' if ok else '**不一致**'} |")

    print(f"\n分层违规（记录值，仅提示）：{layering}")
    if failures:
        print("\n".join(failures))
        return 1
    print("\n文档与产物一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
