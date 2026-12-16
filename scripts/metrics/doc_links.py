"""Check that file references inside the refactor docs still resolve.

Docs are written by hand and drift: a test can be renamed, a module can move, and
the sentence pointing at it stays behind. This walks every path-like reference in
``docs/重构v2/*.md`` and resolves it three ways: repository path, docs path, and a
git-wide basename search. Anything that still cannot be found is reported.

Deliberate exceptions:
  * absolute paths outside the repository (for example the D-drive summaries),
  * brace shorthands such as ``_shared/{preview,shell}.py``,
  * documented gaps that are supposed to be absent (``ports/market_index.py``).

Usage:
    python scripts/metrics/doc_links.py
    python scripts/metrics/doc_links.py --allow ports/market_index.py
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "重构v2"
REFERENCE = re.compile(r"`([^`\s]*?[\./][^`\s]*?)`")
SUFFIX = re.compile(r"\.(md|json|csv|py|patch|zip|yaml|yml|sql|css|js)$")
SKIP_DIRS = {".venv", ".git", "node_modules", "__pycache__", "build", ".ruff_cache"}
# 生成物/本地临时目录：按 .gitignore 不入库，干净检出中本来就不存在，
# 文档里对它们的引用属于“可复跑产物路径”，不参与可解析性检查。
GENERATED_PREFIXES = ("artifacts/", ".tmp/")

DEFAULT_ALLOW = {
    # 2026-11-22 复核确认：11-20/11-21 的归档已不在磁盘，文档保留历史名称。
    'artifacts/history/重构v2_工作树快照_20261121.zip',
    '重构v2_工作树快照_20261121.zip',
    '重构v2_工作树改动_20261121.patch',
    '重构v2_基线快照_20261120.zip',
    '重构v2_基线工作树_20261120.patch',
    # 历史设计稿/临时产物名：保留引用，避免改写历史记录。
    '.tmp/metrics/last_groups.json',
    'monitoring/模型.py',
    'tests/unit/test_回归器自检_v1.py',
    '残留环切断方案_v1.md',
    '指标对比_v1.md',
    # 已登记的数据缺口：端口清单明确标注“待数据源口径确认”。
    'ports/market_index.py',
    # 2026-11-22 工作树检查点（归档已清理，文档保留历史名；该引用无 artifacts/ 前缀）。
    '重构v2_检查点_工作树改动_20261122.patch',
    # 历史报告引用的规划文件 / 一次性产物（从未入库或已随归档清理）。
    'data/index_source.py',
    'tests/unit/test_rollback_artifacts_v1.py',
    '阶段0_现状盘点_v1.md',
    '阶段5_数据新鲜度核查_v1.md',
    '阶段7_终值_20261120.json',
    '覆盖率_v4_20261120.json',
    'test_matrix.json',
    'metrics.json',
    # 2026-12-16 第 6 轮清理：一次性重构工具与性能测量脚本已删除，历史报告保留原名。
    'scripts/metrics/report_audit.py',
    'scripts/metrics/restore_drill.py',
    'scripts/metrics/workspace_snapshot.py',
    'scripts/metrics/test_matrix.py',
    'report_audit.py',
    'restore_drill.py',
    'test_matrix.py',
    'benchmark_daily_hot_paths.py',
    'benchmark_refactor.py',
    'benchmark_storage.py',
    '表格首屏测量_v1.py',
    'scripts/benchmark_daily_hot_paths.py',
    'scripts/benchmark_refactor.py',
    'scripts/benchmark_storage.py',
    'scripts/表格首屏测量_v1.py',
    'scripts/metrics/collect_group_results.py',
}


def _basenames() -> set[str]:
    names: set[str] = set()
    for path in REPO.rglob("*"):
        if set(path.parts) & SKIP_DIRS or not path.is_file():
            continue
        names.add(path.name)
    return names


def _refs(md: Path) -> list[str]:
    found = []
    for ref in REFERENCE.findall(md.read_text(encoding="utf-8")):
        if not SUFFIX.search(ref):
            continue
        if re.match(r"^[A-Za-z]:", ref) or "{" in ref or "*" in ref or ref.startswith("http"):
            continue
        if "<" in ref or ">" in ref:
            continue  # 模板占位路径（如 <root>/<strategy_id>/metrics.json），不是仓库文件
        if ref.startswith(GENERATED_PREFIXES):
            continue
        found.append(ref)
    return sorted(set(found))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="doc reference check")
    parser.add_argument("--allow", action="append", default=[], help="known-absent reference")
    args = parser.parse_args(argv)
    allowed = DEFAULT_ALLOW | set(args.allow)

    names = _basenames()
    unresolved: dict[str, list[str]] = {}
    checked = 0
    for md in sorted(DOCS.glob("*.md")):
        for ref in _refs(md):
            checked += 1
            if ref in allowed:
                continue
            if (REPO / ref).exists() or (DOCS / ref).exists():
                continue
            if ref.split("/")[-1] in names:
                continue
            unresolved.setdefault(md.name, []).append(ref)

    print("| 文档 | 检查的路径引用 | 无法解析 |")
    print("|---|---|---|")
    print(f"| docs/重构v2/*.md | {checked} | {sum(len(v) for v in unresolved.values())} |")
    if not unresolved:
        print(chr(10) + "文档里的文件引用全部可解析")
        return 0
    for md, refs in unresolved.items():
        print(chr(10) + md)
        for ref in refs:
            print("  - " + ref)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
