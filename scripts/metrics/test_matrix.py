"""Per-file test baseline matrix with per-file timeout.

Runs every tests/**/test_*.py in its own pytest process so a single hanging
file cannot block the whole baseline. Writes JSON + prints a summary.

DEPRECATED for day-to-day use: prefer test_matrix_parallel.py (same per-file
isolation, but 4 workers, a private short --basetemp per file, and resumable
state). This serial version is kept only because earlier reports reference its
JSON output path.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
PY = ROOT / ".venv" / "Scripts" / "python.exe"
OUT = ROOT / ".tmp" / "metrics" / "test_matrix.json"
TIMEOUT = 420


def files() -> list[Path]:
    return sorted(p for p in TESTS.rglob("test_*.py"))


def main() -> int:
    results = []
    started_all = time.perf_counter()
    for path in files():
        rel = path.relative_to(ROOT).as_posix()
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                [str(PY), "-u", "-m", "pytest", rel, "-q", "--tb=line",
                 "-p", "no:cacheprovider", "--no-header"],
                cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT,
                encoding="utf-8", errors="replace",
            )
            tail = [line for line in completed.stdout.strip().splitlines() if line.strip()]
            summary = tail[-1] if tail else ""
            results.append({
                "file": rel,
                "returncode": completed.returncode,
                "summary": summary,
                "seconds": round(time.perf_counter() - started, 1),
                "failures": [line for line in tail if line.startswith("FAILED") or "Error" in line][:8],
            })
        except subprocess.TimeoutExpired:
            results.append({
                "file": rel,
                "returncode": "timeout",
                "summary": f"timeout>{TIMEOUT}s",
                "seconds": round(time.perf_counter() - started, 1),
                "failures": [],
            })
        print(f"{results[-1]['seconds']:7.1f}s rc={results[-1]['returncode']} {rel} :: {results[-1]['summary'][:90]}", flush=True)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"total_seconds": round(time.perf_counter() - started_all, 1), "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    bad = [r for r in results if r["returncode"] != 0]
    print(f"\nfiles={len(results)} bad={len(bad)} total={results and round(time.perf_counter() - started_all, 1)}s")
    for item in bad:
        print("BAD", item["file"], item["returncode"], item["summary"][:120])
    return 0


if __name__ == "__main__":
    sys.exit(main())
