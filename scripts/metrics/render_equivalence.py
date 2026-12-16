"""Render every dashboard page under two source roots and compare SHA-256.

Why: unit tests prove functions behave; this proves the *rendered artifacts*
from a real 1.6 MB payload are byte-identical before and after a refactor.

Usage:
    python scripts/metrics/render_equivalence.py \
        --old-root .tmp/metrics/snapshot/src \
        --new-root src \
        --payload deliverables/美股前100指标数据.json

Exit code 1 if any page differs or errors.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

WORKER = r'''
import hashlib, json, sys
from pathlib import Path
payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
meta = {
    "as_of": payload.get("as_of"),
    "data_cutoff": payload.get("data_cutoff"),
    "price_basis": payload.get("price_basis"),
    "provider": payload.get("provider"),
    "research_only": payload.get("research_only"),
    "generated_at": ((payload.get("market") or {}).get("generated_at")),
}
from inv_trend.observability.静态展示.快照看板 import render_snapshot_page
from inv_trend.observability.静态展示.方向总览 import render_direction_overview
from inv_trend.observability.静态展示.决策面板 import render_decision_desk
from inv_trend.observability.静态展示.市场温度面板 import render_market_thermometer
from inv_trend.observability.静态展示.策略详情 import render_strategy_page
pages = {
    "snapshot": lambda: render_snapshot_page(payload, meta),
    "direction": lambda: render_direction_overview(payload, meta),
    "desk": lambda: render_decision_desk(payload, meta),
    "thermo": lambda: render_market_thermometer(payload, meta, []),
    "strategy": lambda: render_strategy_page(payload, meta, {}),
}
out = {}
for name, render in pages.items():
    try:
        html = render()
        out[name] = {"sha256": hashlib.sha256(html.encode()).hexdigest(), "bytes": len(html)}
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": f"{type(exc).__name__}: {exc}"}
print(json.dumps(out, ensure_ascii=False))
'''


def render_under(root: Path, payload: Path) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str((REPO / root).resolve() if not Path(root).is_absolute() else root)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-c", WORKER, str(payload.resolve())],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", env=env,
    )
    if result.returncode != 0:
        raise SystemExit(f"渲染失败 ({root}):\n{result.stdout[-800:]}\n{result.stderr[-800:]}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old-root", default=".tmp/metrics/snapshot/src")
    parser.add_argument("--new-root", default="src")
    parser.add_argument("--payload", default="deliverables/美股前100指标数据.json")
    parser.add_argument(
        "--expected-bytes",
        help="JSON {page: bytes} recorded from the frozen baseline; used when its source tree is gone",
    )
    args = parser.parse_args()

    payload = REPO / args.payload
    if not payload.is_file():
        raise SystemExit(f"缺少 payload: {payload}")
    new = render_under(Path(args.new_root), payload)
    if args.expected_bytes:
        expected = json.loads(Path(args.expected_bytes).read_text(encoding="utf-8"))
        print("| 页面 | 基线字节数（记录） | 现在字节数 | 结果 |")
        print("|---|---|---|---|")
        failures = []
        for name in sorted(name for name, value in expected.items() if isinstance(value, int)):
            actual = new.get(name, {})
            same = "error" not in actual and actual.get("bytes") == expected[name]
            if not same:
                failures.append(name)
            print(
                f"| {name} | {expected[name]} | {actual.get('bytes', actual.get('error'))} "
                f"| {'相同' if same else '**不同**'} |"
            )
        if failures:
            print(f"\n{len(failures)} 个页面与记录字节数不一致: {', '.join(failures)}")
            return 1
        print("\n全部页面的字节数与基线记录一致（基线源码树缺失时的降级口径）")
        return 0
    old = render_under(Path(args.old_root), payload)

    print("| 页面 | 基线 SHA-256 | 现在 SHA-256 | 字节数 | 结果 |")
    print("|---|---|---|---|---|")
    failures = []
    for name in sorted(set(old) | set(new)):
        before, after = old.get(name, {}), new.get(name, {})
        if "error" in before or "error" in after:
            failures.append(name)
            print(f"| {name} | {before.get('error', before.get('sha256'))} | {after.get('error', after.get('sha256'))} | — | ERROR |")
            continue
        same = before["sha256"] == after["sha256"]
        if not same:
            failures.append(name)
        print(f"| {name} | {before['sha256'][:16]}… | {after['sha256'][:16]}… | {after['bytes']} | {'相同' if same else '**不同**'} |")

    if failures:
        print(f"\n{len(failures)} 个页面渲染不一致: {', '.join(failures)}")
        return 1
    print("\n全部页面渲染逐字节相同")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
