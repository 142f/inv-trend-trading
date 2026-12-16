"""Snapshot the uncommitted working tree (patch + zip) so it can be restored.

Why a dedicated script: the first hand-rolled attempt wrote the archive into a
directory it was also archiving, so the zip archived itself and grew to 18 GB
before the run was killed. Exclusions and a size guard are not optional here.

Output (under artifacts/history/):
  * <name>_工作树改动_<stamp>.patch   -- git diff --binary HEAD, tracked changes
  * <name>_工作树快照_<stamp>.zip     -- every changed/untracked file (skip list)

Usage:
    python scripts/metrics/workspace_snapshot.py --name 重构v2 --stamp 20261121
"""

from __future__ import annotations

import argparse
import subprocess
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HISTORY = REPO / "artifacts" / "history"
SKIP_PARTS = {".venv", ".tmp", "__pycache__", "build", "node_modules", ".git", ".ruff_cache"}
SKIP_SUFFIX = {".zip", ".patch"}      # never archive an archive
MAX_MB = 200


def _changed_paths() -> list[str]:
    raw = subprocess.run(["git", "status", "--porcelain=v1", "-z"],
                         cwd=REPO, capture_output=True).stdout.decode("utf-8", "replace")
    paths: list[str] = []
    for entry in raw.split(chr(0)):
        if not entry.strip():
            continue
        name = entry[3:]
        if "->" in name:
            name = name.split("->")[-1].strip()
        paths.append(name)
    return list(dict.fromkeys(paths))


def _keep(relative: str) -> bool:
    path = Path(relative)
    if set(path.parts) & SKIP_PARTS:
        return False
    if path.suffix.lower() in SKIP_SUFFIX:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="snapshot the uncommitted working tree")
    parser.add_argument("--name", default="重构v2")
    parser.add_argument("--stamp", required=True, help="yyyymmdd tag used in the filenames")
    args = parser.parse_args(argv)

    HISTORY.mkdir(parents=True, exist_ok=True)
    archive = HISTORY / f"{args.name}_工作树快照_{args.stamp}.zip"
    patch = HISTORY / f"{args.name}_工作树改动_{args.stamp}.patch"

    kept = [p for p in _changed_paths() if _keep(p)]
    written = 0
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for relative in kept:
            path = REPO / relative
            if path.is_file():
                bundle.write(path, arcname=relative)
                written += 1
            elif path.is_dir():
                for child in path.rglob("*"):
                    if child.is_file() and _keep(str(child.relative_to(REPO))):
                        bundle.write(child, arcname=str(child.relative_to(REPO)).replace(chr(92), "/"))
                        written += 1
            if written > 20000 or archive.stat().st_size > MAX_MB * 1024 * 1024:
                print("aborting: snapshot exceeded the size guard (self-inclusion?)")
                bundle.close()
                archive.unlink(missing_ok=True)
                return 1

    diff = subprocess.run(["git", "diff", "--binary", "HEAD"], cwd=REPO, capture_output=True).stdout
    patch.write_bytes(diff)

    with zipfile.ZipFile(archive) as bundle:
        corrupt = bundle.testzip()
    print(f"| 快照文件 | {written} 个 |")
    print(f"| zip 体积 | {archive.stat().st_size / 1048576:.1f} MB |")
    print(f"| patch 体积 | {patch.stat().st_size / 1048576:.2f} MB |")
    print(f"| zip 完整性 | {'ok' if corrupt is None else corrupt} |")
    check = subprocess.run(["git", "apply", "--reverse", "--check", str(patch)],
                           cwd=REPO, capture_output=True, text=True)
    print(f"| patch 可逆校验 | rc={check.returncode} |")
    return 0 if corrupt is None and check.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
