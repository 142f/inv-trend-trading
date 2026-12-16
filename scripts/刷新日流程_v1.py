"""CLI: 每日刷新（快照 -> 指标），失败即停并写 artifacts/refresh_log。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.application.daily.refresh_pipeline import plan_steps, run_steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="每日刷新编排")
    parser.add_argument("--dry-run", action="store_true", help="只打印步骤，不执行")
    parser.add_argument("--log-dir", default=str(ROOT / "artifacts" / "refresh_log"))
    args = parser.parse_args(argv)
    steps = plan_steps()
    if args.dry_run:
        print(json.dumps({"steps": [{"name": s.name, "argv": list(s.argv)} for s in steps]},
                         ensure_ascii=False, indent=2))
        return 0
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = Path(args.log_dir) / f"{stamp}.json"
    payload = run_steps(steps, log_path=log_path)
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
