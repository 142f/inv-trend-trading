"""Rollback drill: prove the baseline ref still reproduces the recorded baseline metrics.

Steps: create a detached worktree at the baseline ref (default tag
``refactor-baseline-20261216``), optionally apply a patch, measure it with
``scripts/metrics/architecture.py``, compare to the recorded baseline JSON,
then remove the worktree. Nothing in the working tree is touched.

Usage: python scripts/metrics/rollback_drill.py [--patch P] [--commit REF] [--expected JSON] [--keep]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
METRICS = REPO / "artifacts" / "metrics"
DEFAULT_EXPECTED = REPO / "docs" / "重构v2" / "架构基线_20261216.json"
DEFAULT_COMMIT = "refactor-baseline-20261216"
WORKTREE = REPO / ".tmp" / "rollback-drill"


def run(args: list[str], cwd: Path = REPO, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=check)


def expected_baseline(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"缺少基线指标文件 {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "modules": data["totals"]["modules"],
        "cycles": data["cycles"]["module_cycle_count"],
        "layering": data["layering"]["violation_count"],
        "utilisation": round(data["reuse"]["utilisation_rate"], 4),
        "dead": data["reuse"]["dead_symbol_count"],
    }


def measure(tree: Path, out: Path) -> dict:
    result = run([sys.executable, "scripts/metrics/architecture.py", "--json", str(out), "--quiet"], cwd=tree)
    if result.returncode != 0:
        raise SystemExit(f"rollback tree 度量失败:\n{result.stdout[-500:]}\n{result.stderr[-500:]}")
    data = json.loads(out.read_text(encoding="utf-8"))
    return {
        "modules": data["totals"]["modules"],
        "cycles": data["cycles"]["module_cycle_count"],
        "layering": data["layering"]["violation_count"],
        "utilisation": round(data["reuse"]["utilisation_rate"], 4),
        "dead": data["reuse"]["dead_symbol_count"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--patch", default=None, help="optional patch applied on top of the baseline ref")
    parser.add_argument("--commit", default=DEFAULT_COMMIT)
    parser.add_argument("--expected", default=str(DEFAULT_EXPECTED))
    parser.add_argument("--keep", action="store_true", help="保留 worktree 供人工检查")
    args = parser.parse_args()

    patch = Path(args.patch) if args.patch else None
    if patch is not None and not patch.is_file():
        raise SystemExit(f"缺少补丁: {patch}")

    shutil.rmtree(WORKTREE, ignore_errors=True)
    run(["git", "worktree", "prune"])
    added = run(["git", "worktree", "add", "--detach", str(WORKTREE), args.commit])
    if added.returncode != 0:
        raise SystemExit(f"创建 worktree 失败（基线 ref: {args.commit}）:\n{added.stderr[-500:]}")

    try:
        if patch is not None:
            applied = run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=WORKTREE)
            if applied.returncode != 0:
                raise SystemExit(f"补丁应用失败:\n{applied.stderr[-800:]}")
            print("补丁已应用")
        else:
            print(f"未提供补丁：直接度量基线 ref {args.commit} 的源码树")

        out = METRICS / "rollback_drill.json"
        actual = measure(WORKTREE, out)
        expected = expected_baseline(Path(args.expected))
    finally:
        if args.keep:
            print(f"保留 worktree: {WORKTREE}")
        else:
            shutil.rmtree(WORKTREE, ignore_errors=True)
            run(["git", "worktree", "prune"])

    print("| 指标 | 回滚后实测 | 基线记录 | 结果 |")
    print("|---|---|---|---|")
    failures = []
    for key in ("modules", "cycles", "layering", "utilisation", "dead"):
        ok = actual[key] == expected[key]
        if not ok:
            failures.append(key)
        print(f"| {key} | {actual[key]} | {expected[key]} | {'一致' if ok else '**不一致**'} |")

    if failures:
        print(f"\n回滚演练未通过: {failures}")
        return 1
    print("\n回滚演练通过：基线 ref 的指标与记录完全一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())