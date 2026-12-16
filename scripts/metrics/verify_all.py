"""Run every repository gate in one shot and summarise the outcome.

Steps (each can be skipped):
  1. gate.py            — ruff 存量 / import 时环 / raw 环 / 分层违规（+覆盖率）
  2. render_equivalence — 真实载荷下 5 个看板页与基线快照逐字节比较
  3. restore_drill      — 从归档还原工作树并冒烟（--restore 时执行）
  4. test_matrix_parallel — 逐文件回归（4 进程、每文件独立短 basetemp，--matrix 时执行）

Usage:
    python scripts/metrics/verify_all.py            # 快速：门禁 + 渲染等价
    python scripts/metrics/verify_all.py --matrix   # 追加全量回归（192 个测试文件 / 约 9 分钟）
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
METRICS = Path(__file__).resolve().parent


def run(script: str, *args: str) -> int:
    result = subprocess.run(
        [sys.executable, str(METRICS / script), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    tail = [line for line in (result.stdout or "").splitlines() if line.strip()][-6:]
    print(f"\n--- {script} {' '.join(args)} (exit {result.returncode}) ---")
    for line in tail:
        print(line)
    if result.returncode not in (0,) and result.stderr.strip():
        print(result.stderr.strip()[-600:])
    return result.returncode


def ensure_architecture_artifact() -> None:
    """doc_consistency 读取当前架构产物；清理 artifacts 后一键复跑时自动补生成。"""
    import datetime

    out_dir = REPO / "artifacts" / "metrics"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"当前架构_{datetime.date.today():%Y%m%d}.json"
    subprocess.run(
        [sys.executable, str(METRICS / "architecture.py"), "--json", str(out), "--quiet"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--coverage", action="store_true", help="gate 同时校验覆盖率")
    parser.add_argument("--matrix", action="store_true", help="追加逐文件全量回归")
    parser.add_argument("--restore", action="store_true", help="追加还原演练（从归档重建工作树并冒烟）")
    args = parser.parse_args()

    ensure_architecture_artifact()
    results: list[tuple[str, int]] = []
    has_coverage = any(
        path.is_file() for path in (REPO / ".coverage", REPO / ".tmp" / "metrics" / ".coverage")
    )
    gate_args = ["--coverage"] if args.coverage or has_coverage else []
    results.append(("gate", run("gate.py", *gate_args)))
    baseline_record = REPO / "docs" / "重构v2" / "渲染基线_记录_20261216.json"
    if (REPO / ".tmp" / "metrics" / "snapshot" / "src").is_dir():
        results.append(("render_equivalence", run("render_equivalence.py")))
    elif baseline_record.is_file():
        results.append((
            ("render_equivalence(records)", run(
                "render_equivalence.py", "--expected-bytes",
                str(baseline_record.relative_to(REPO)),
            ))
        ))
    else:
        print("\n[skip] render_equivalence: 缺少渲染基线记录 docs/重构v2/渲染基线_记录_20261216.json")
    results.append(("doc_consistency", run("doc_consistency.py")))
    results.append((
        ("doc_links", run(
            "doc_links.py", "--allow", "ports/market_index.py",
            "--allow", "data/lineage_reader.py", "--allow", "infra/sqlite.py",
        ))
    ))
    baseline_arch = REPO / "docs" / "重构v2" / "架构基线_20261216.json"
    if baseline_arch.is_file():
        results.append(("rollback_drill", run("rollback_drill.py")))
    else:
        print("\n[skip] rollback_drill: 缺少架构基线 docs/重构v2/架构基线_20261216.json")

    if args.restore:
        results.append(("restore_drill", run("restore_drill.py")))
    if args.matrix:
        # 这两个用例需要本机 Chrome（playwright install chrome），缺浏览器时必然失败；
        # 渲染等价性由 render_equivalence 独立兜底，所以这里显式登记为环境跳过。
        results.append((
            ("test_matrix_parallel", run(
                "test_matrix_parallel.py",
                "--skip", "test_站点骨架.py",
                "--skip", "test_美股前100指标_像素.py",
            ))
        ))

    print("\n| 检查 | 退出码 | 结果 |")
    print("|---|---|---|")
    for name, code in results:
        print(f"| {name} | {code} | {'PASS' if code == 0 else 'FAIL'} |")
    failed = [name for name, code in results if code != 0]
    if failed:
        print(f"\n未通过: {', '.join(failed)}")
        return 1
    print("\n全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
