"""One-command quality gate for this repo (non-zero exit on any regression).

Checks, in order:
  1. ruff on src/ must not exceed the recorded baseline (default 182).
  2. Import-time import cycles must stay at zero.
  3. Raw cycles / upward-layer violations must not exceed the recorded ceiling.
  4. Optional: statement coverage must reach the threshold (slow; --coverage).

Usage:
    python scripts/metrics/gate.py            # fast gate
    python scripts/metrics/gate.py --coverage # also verify coverage
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import architecture as A  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

BASELINE = {
    "ruff_src": 182,          # 存量告警数：只允许持平或下降
    "import_time_cycles": 0,
    "raw_cycles": 0,        # 2026-12-16：Q2 切断 daily_pipeline<->legacy_runtime_adapter 后锁定为 0
    "layering_violations": 4,
    "coverage_percent": 80.0,
}


def ruff_count() -> int:
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "src", "--output-format", "json"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8",
    )
    try:
        return len(json.loads(result.stdout or "[]"))
    except json.JSONDecodeError:
        raise SystemExit(f"ruff output was not JSON:\n{result.stdout[:400]}\n{result.stderr[:400]}")


def arch_metrics() -> dict[str, int]:
    data = A.collect(REPO / "src" / "inv_trend")
    modules = list(data["modules"])
    import_time = A.strongly_connected(data["edges"], modules)
    raw = {m: set(t) for m, t in data["edges"].items()}
    for m, t in list(data["deferred_edges"]) + list(data["type_only_edges"]):
        if t in data["modules"]:
            raw.setdefault(m, set()).add(t)
    for m in modules:
        raw.setdefault(m, set())
    raw_cycles = A.strongly_connected(raw, modules)

    # 与 architecture.py 口径一致：按"层对"去重计数，而不是按每条边。
    rank = {layer: i for i, layer in enumerate(A.LAYER_ORDER)}
    pairs: set[tuple[str, str]] = set()
    for source, targets in data["edges"].items():
        source_layer = A.top_package(source)
        if source_layer in A.LAYER_EXEMPT_ROOTS:
            continue
        for target in targets:
            target_layer = A.top_package(target)
            if target_layer in A.LAYER_EXEMPT_ROOTS:
                continue
            if source_layer in rank and target_layer in rank and rank[target_layer] > rank[source_layer]:
                pairs.add((source_layer, target_layer))
    return {
        "import_time_cycles": len(import_time),
        "raw_cycles": len(raw_cycles),
        "layering_violations": len(pairs),
    }


def coverage_percent() -> float | None:
    """读最近一次合并后的覆盖率数据；找不到数据文件时明确返回 None。"""

    candidates = [
        Path(os.environ.get("COVERAGE_FILE", "") or ""),
        REPO / ".coverage",
        REPO / ".tmp" / "metrics" / "cov" / ".coverage",
        REPO / ".tmp" / "metrics" / ".coverage",
    ]
    existing = [path for path in candidates if path and path.is_file()]
    if not existing:
        return None
    # 取最新的一份：多轮定向测量会在仓库根部留下局部 .coverage，
    # 而"全量合并"的数据在 .tmp/metrics/cov/ 下，按 mtime 选才不会被旧文件骗到。
    data_file = max(existing, key=lambda path: path.stat().st_mtime)
    out = REPO / ".tmp" / "metrics" / "coverage_gate.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "coverage", "json", f"--data-file={data_file}", "-o", str(out)],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8",
    )
    # coverage json 在 fail_under 不达标时以非零退出，但报表仍会写出，所以只看文件。
    if not out.is_file():
        return None
    try:
        return float(json.loads(out.read_text(encoding="utf-8"))["totals"]["percent_covered"])
    except (json.JSONDecodeError, KeyError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--coverage", action="store_true", help="also verify statement coverage")
    args = parser.parse_args()

    rows: list[tuple[str, str, str, bool]] = []

    ruff = ruff_count()
    rows.append(("ruff(src) 存量告警", str(ruff), f"<= {BASELINE['ruff_src']}", ruff <= BASELINE["ruff_src"]))

    metrics = arch_metrics()
    rows.append(("import 时循环", str(metrics["import_time_cycles"]),
                 f"<= {BASELINE['import_time_cycles']}", metrics["import_time_cycles"] <= BASELINE["import_time_cycles"]))
    rows.append(("raw 循环（含调用时边）", str(metrics["raw_cycles"]),
                 f"<= {BASELINE['raw_cycles']}", metrics["raw_cycles"] <= BASELINE["raw_cycles"]))
    rows.append(("上行依赖违规", str(metrics["layering_violations"]),
                 f"<= {BASELINE['layering_violations']}", metrics["layering_violations"] <= BASELINE["layering_violations"]))

    if args.coverage:
        percent = coverage_percent()
        ok = percent is not None and percent >= BASELINE["coverage_percent"]
        rows.append(("语句覆盖率", "—" if percent is None else f"{percent:.2f}%",
                     f">= {BASELINE['coverage_percent']:.0f}%", ok))

    print("| 门禁项 | 实测 | 阈值 | 结果 |")
    print("|---|---|---|---|")
    for name, actual, limit, ok in rows:
        print(f"| {name} | {actual} | {limit} | {'PASS' if ok else 'FAIL'} |")
    failed = [row for row in rows if not row[3]]
    if failed:
        print(f"\n{len(failed)} 项门禁未通过")
        return 1
    print("\n全部门禁通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
