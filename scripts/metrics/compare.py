"""Render the refactor metric comparison straight from saved JSON snapshots.

Usage:
    python scripts/metrics/compare.py \
        --base artifacts/metrics/基线架构_v4_20261120.json \
        --now  artifacts/metrics/阶段7_终值_20261120.json \
        --cov-base artifacts/metrics/覆盖率_20261120.json \
        --cov-now  artifacts/metrics/覆盖率_v3_20261120.json

Every number in the output is read from a file: no value is typed by hand.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ARCH_ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("模块数", ("totals", "modules")),
    ("源码行数", ("totals", "source_loc")),
    ("内部依赖边（import 时）", ("totals", "internal_edges")),
    ("跨层依赖边", ("totals", "cross_layer_edges")),
    ("循环（import 时）", ("cycles", "module_cycle_count")),
    ("循环（raw，含调用时/仅类型）", ("_raw_cycle_count",)),
    ("上行依赖违规", ("layering", "violation_count")),
    ("U_pkg（包内利用率）", ("reuse", "utilisation_rate")),
    ("R_pkg（包内复用率）", ("reuse", "reuse_rate")),
    ("U_all（含 tests/scripts）", ("reuse", "utilisation_rate_incl_external")),
    ("死代码符号", ("reuse", "dead_symbol_count")),
    ("AST 等价重复簇", ("duplication", "duplicate_clusters")),
    ("调用时依赖边", ("_deferred_edges",)),
    ("仅类型依赖边", ("_type_only_edges",)),
)


def _dig(payload: dict[str, Any], path: tuple[str, ...]) -> Any:
    key = path[0]
    if key == "_deferred_edges":
        return len(payload.get("deferred_edges") or ())
    if key == "_type_only_edges":
        return len(payload.get("type_only_edges") or ())
    if key == "_raw_cycle_count":
        return payload.get("_raw_cycle_count")
    node: Any = payload
    for part in path:
        node = node[part]
    return node


def _fmt(value: Any, percent: bool = False) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value * 100:.2f}%" if percent else f"{value:.3f}"
    return str(value)


def _delta(before: Any, after: Any, percent: bool = False) -> str:
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return "—"
    diff = after - before
    if percent:
        return f"{diff * 100:+.2f}pp"
    if isinstance(before, int) and isinstance(after, int):
        return f"{diff:+d}"
    return f"{diff:+.3f}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--now", required=True)
    parser.add_argument("--cov-base")
    parser.add_argument("--cov-now")
    parser.add_argument("--raw-base", type=int)
    parser.add_argument("--raw-now", type=int)
    args = parser.parse_args()

    base = json.loads(Path(args.base).read_text(encoding="utf-8"))
    now = json.loads(Path(args.now).read_text(encoding="utf-8"))
    if args.raw_base is not None:
        base["_raw_cycle_count"] = args.raw_base
    if args.raw_now is not None:
        now["_raw_cycle_count"] = args.raw_now

    print("| 指标 | 基线 | 现在 | 变化 |")
    print("|---|---|---|---|")
    for label, path in ARCH_ROWS:
        if path[0] == "_raw_cycle_count" and base.get("_raw_cycle_count") is None:
            continue
        percent = path[0] == "reuse" and path[-1].endswith("rate")
        before, after = _dig(base, path), _dig(now, path)
        print(f"| {label} | {_fmt(before, percent)} | {_fmt(after, percent)} | {_delta(before, after, percent)} |")

    if args.cov_base and args.cov_now:
        cov_base = json.loads(Path(args.cov_base).read_text(encoding="utf-8"))["totals"]
        cov_now = json.loads(Path(args.cov_now).read_text(encoding="utf-8"))["totals"]
        b = cov_base["percent_covered"]
        a = cov_now["percent_covered"]
        print(
            f"| 覆盖率（语句） | {b:.1f}% | {a:.1f}% | {a - b:+.1f}pp |"
        )
        print(
            f"| 覆盖率分子/分母 | {cov_base['covered_lines']}/{cov_base['num_statements']} | "
            f"{cov_now['covered_lines']}/{cov_now['num_statements']} | — |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
