"""Aggregate the per-group pytest logs into one machine-readable count file."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOGS = REPO / ".tmp" / "metrics"


def main() -> int:
    passed = failed = errors = 0
    groups = []
    for path in sorted(LOGS.glob("gc*.log")):
        text = path.read_text(encoding="utf-8", errors="replace")
        p = re.findall(r"(\d+) passed", text)
        f = re.findall(r"(\d+) failed", text)
        e = re.findall(r"(\d+) error", text)
        group = {
            "log": path.name,
            "passed": int(p[-1]) if p else 0,
            "failed": int(f[-1]) if f else 0,
            "errors": int(e[-1]) if e else 0,
        }
        groups.append(group)
        passed += group["passed"]
        failed += group["failed"]
        errors += group["errors"]
    payload = {"groups": groups, "passed": passed, "failed": failed, "errors": errors}
    target = LOGS / "last_groups.json"
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"groups={len(groups)} passed={passed} failed={failed} errors={errors}")
    return 0 if failed == 0 and errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
