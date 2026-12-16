"""Restore drill: rebuild the uncommitted working tree from the archived materials.

Proves the safety net, not just the intent:
  1. create a detached worktree at the recorded base commit,
  2. apply the exported patch (tracked changes),
  3. extract the snapshot zip on top (untracked new files),
  4. import every package module from the restored tree,
  5. drop the worktree again.

Usage:
    python scripts/metrics/restore_drill.py
    python scripts/metrics/restore_drill.py --patch PATH --snapshot PATH --base COMMIT
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HISTORY = REPO / "artifacts" / "history"
DEFAULT_PATCH = HISTORY / "重构v2_工作树改动_20261121.patch"
DEFAULT_SNAPSHOT = HISTORY / "重构v2_工作树快照_20261121.zip"
SCRATCH = REPO / ".tmp" / "restore_drill"


def _git(*args: str, cwd: Path = REPO) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="restore the working tree from the archive")
    parser.add_argument("--patch", default=None, help="defaults to the newest archived working-tree patch")
    parser.add_argument("--snapshot", default=None, help="defaults to the newest archived snapshot zip")
    parser.add_argument("--base", default="c38f4bb")
    parser.add_argument("--keep", action="store_true", help="keep the scratch worktree for inspection")
    args = parser.parse_args(argv)

    # git apply runs inside the scratch worktree, so relative CLI paths must be resolved here.
    def _newest(pattern: str, fallback: Path) -> Path:
        found = sorted(HISTORY.glob(pattern), key=lambda path: path.stat().st_mtime)
        return found[-1] if found else fallback

    patch = Path(args.patch).resolve() if args.patch else _newest("*_工作树改动_*.patch", DEFAULT_PATCH)
    snapshot = (
        Path(args.snapshot).resolve() if args.snapshot else _newest("*_工作树快照_*.zip", DEFAULT_SNAPSHOT)
    )
    for path in (patch, snapshot):
        if not path.is_file():
            print(f"missing material: {path}")
            return 1

    shutil.rmtree(SCRATCH, ignore_errors=True)
    _git("worktree", "prune")
    created = _git("worktree", "add", "--detach", str(SCRATCH), args.base)
    if created.returncode != 0:
        print("worktree add failed:", created.stderr[:400])
        return 1

    try:
        applied = _git("apply", "--binary", str(patch), cwd=SCRATCH)
        if applied.returncode != 0:
            print("patch apply failed:", applied.stderr[:400])
            return 1

        with zipfile.ZipFile(snapshot) as bundle:
            bundle.extractall(SCRATCH)
            extracted = len(bundle.namelist())

        probe = subprocess.run(
            [sys.executable, "-c",
             "import sys, pkgutil, importlib\n"
             "sys.path.insert(0, r'" + str(SCRATCH / "src") + "')\n"
             "import inv_trend\n"
             "mods = sorted(m.name for m in pkgutil.walk_packages(inv_trend.__path__, prefix='inv_trend.'))\n"
             "bad = []\n"
             "for name in mods:\n"
             "    try:\n"
             "        importlib.import_module(name)\n"
             "    except Exception as exc:\n"
             "        bad.append(name + ': ' + type(exc).__name__)\n"
             "print(len(mods), len(bad))\n"
             "print(chr(10).join(bad))"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        head = (probe.stdout or "").strip().splitlines()
        if probe.returncode != 0 or not head:
            print("import smoke failed:", (probe.stderr or "")[:400])
            return 1
        modules, failures = head[0].split()
        print(f"| 还原材料 | 补丁 {patch.name} + 快照 {snapshot.name}（{extracted} 个文件） |")
        print(f"| 基线提交 | {args.base} |")
        print(f"| 还原后模块导入 | {modules} 个模块，失败 {failures} |")
        if failures != "0":
            print(chr(10).join(head[1:6]))
            return 1
        print(chr(10) + "还原演练通过：从归档可重建出可导入的工作树")
        return 0
    finally:
        if args.keep:
            print(f"kept scratch worktree: {SCRATCH}")
        else:
            _git("worktree", "remove", "--force", str(SCRATCH))
            _git("worktree", "prune")


if __name__ == "__main__":
    raise SystemExit(main())
