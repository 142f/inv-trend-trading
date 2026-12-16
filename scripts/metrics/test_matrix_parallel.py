"""Faster, resumable per-file regression matrix (drop-in alternative to test_matrix.py).

Why this exists (all three lessons were paid for):
  * One pytest process per file - several monitoring contract files break when
    they share a process (they spawn processes and assert on directory state).
  * A SHORT --basetemp - monitoring tests create deep temp paths and hit the
    Windows 260-character MAX_PATH limit, which shows up as bogus
    FileNotFoundError inside atomic_write.
  * Resumable state - the full tree takes minutes; a crashed or interrupted run
    must not restart from zero.

Usage:
    python scripts/metrics/test_matrix_parallel.py            # all files, 4 workers
    python scripts/metrics/test_matrix_parallel.py --workers 6 --budget 900
    python scripts/metrics/test_matrix_parallel.py --only monitoring --rerun-failed
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import zlib
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
PY = ROOT / ".venv" / "Scripts" / "python.exe"
DEFAULT_STATE = ROOT / ".tmp" / "metrics" / "matrix_parallel.json"
DEFAULT_BASETEMP = r"C:\tp"          # short path keeps temp names under MAX_PATH
PER_FILE_TIMEOUT = 420


def _files(only: str | None) -> list[str]:
    found = sorted(p.relative_to(ROOT).as_posix() for p in TESTS.rglob("test_*.py"))
    if only:
        found = [name for name in found if only in name]
    return found


def _load_state(path: Path) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _run_one(relative: str, basetemp: str, coverage: bool = False,
             timeout: float = PER_FILE_TIMEOUT) -> tuple[str, dict]:
    # unique, short, deterministic temp root per file (parallel-safe)
    slot = Path(basetemp) / format(zlib.crc32(relative.encode()) & 0xFFFFFF, "06x")
    shutil.rmtree(slot, ignore_errors=True)
    started = time.perf_counter()
    try:
        command = [str(PY), "-u", "-m", "pytest", relative, "-q", "--tb=line",
                   "-p", "no:cacheprovider", "--no-header", f"--basetemp={slot}"]
        if coverage:
            command = [str(PY), "-u", "-m", "coverage", "run", "--parallel-mode",
                       "-m", "pytest", relative, "-q", "--tb=line",
                       "-p", "no:cacheprovider", "--no-header", f"--basetemp={slot}"]
        run_env = None
        if coverage:
            run_env = {**os.environ, "COVERAGE_FILE": str(ROOT / ".tmp" / "metrics" / ".coverage")}
        completed = subprocess.run(
            command,
            cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", env=run_env,
        )
        tail = [line for line in completed.stdout.strip().splitlines() if line.strip()]
        return relative, {
            "rc": completed.returncode,
            "summary": tail[-1] if tail else "",
            "seconds": round(time.perf_counter() - started, 1),
            "failures": [line for line in tail if line.startswith("FAILED")][:8],
        }
    except subprocess.TimeoutExpired:
        return relative, {"rc": "timeout", "summary": f"timeout>{timeout:g}s",
                          "seconds": round(time.perf_counter() - started, 1), "failures": []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--budget", type=float, default=0.0, help="seconds; 0 = run to completion")
    parser.add_argument("--only", default=None, help="substring filter on the file path")
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    parser.add_argument("--basetemp", default=DEFAULT_BASETEMP)
    parser.add_argument("--rerun-failed", action="store_true", help="also re-run files recorded as failing")
    parser.add_argument("--fresh", action="store_true", help="ignore recorded state and run everything")
    parser.add_argument("--skip", action="append", default=[],
                        help="substring of files to skip and report as env-skips (repeatable)")
    parser.add_argument("--coverage", action="store_true",
                        help="run each file under coverage and combine into artifacts/metrics/覆盖率_<日期>.json")
    parser.add_argument("--timeout", type=float, default=PER_FILE_TIMEOUT,
                        help="per-file timeout seconds (default 420; coverage runs of heavy files need more)")
    args = parser.parse_args(argv)

    state_path = Path(args.state)
    state = {} if args.fresh else _load_state(state_path)
    wanted = [name for name in _files(args.only)
              if not any(marker in name for marker in args.skip)]
    skipped = [name for name in _files(args.only)
               if any(marker in name for marker in args.skip)]
    todo = [
        name for name in wanted
        if name not in state or (args.rerun_failed and state[name].get("rc") not in (0,))
    ]
    print(f"files={len(wanted)} skipped={len(skipped)} pending={len(todo)} workers={args.workers}",
          flush=True)
    started = time.perf_counter()

    def work(relative: str):
        if args.budget and time.perf_counter() - started > args.budget:
            return None
        return _run_one(relative, args.basetemp, args.coverage, args.timeout)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for item in pool.map(work, todo):
            if item is None:
                continue
            relative, result = item
            state[relative] = result
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{result['seconds']:7.1f}s rc={result['rc']} {relative} :: {result['summary'][:70]}",
                  flush=True)

    scoped = {name: state[name] for name in wanted if name in state}
    bad = {name: row for name, row in scoped.items() if row.get("rc") not in (0,)}
    print(f"\nrecorded={len(scoped)}/{len(wanted)} bad={len(bad)} "
          f"elapsed={round(time.perf_counter() - started, 1)}s")
    for name, row in bad.items():
        print("BAD", name, row.get("rc"), str(row.get("summary"))[:100])
    for name in skipped:
        print("SKIP(env)", name)

    if args.coverage:
        env = {**os.environ, "COVERAGE_FILE": str(ROOT / ".tmp" / "metrics" / ".coverage")}
        (ROOT / ".tmp" / "metrics").mkdir(parents=True, exist_ok=True)
        combined = subprocess.run([str(PY), "-m", "coverage", "combine"], cwd=ROOT, env=env,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
        report = subprocess.run(
            [str(PY), "-m", "coverage", "json", "-o",
             str(ROOT / "artifacts" / "metrics"
                 / f"覆盖率_{time.strftime('%Y%m%d')}.json")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if combined.returncode != 0 or report.returncode != 0:
            print("coverage combine/report failed:", (combined.stderr + report.stderr)[-500:])
            return 1
        print(f"coverage written: artifacts/metrics/覆盖率_{time.strftime('%Y%m%d')}.json")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
