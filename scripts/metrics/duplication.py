"""Fuzzy duplication scan: find functions whose bodies are *nearly* identical.

The exact-hash scan in architecture.py only finds byte-identical bodies. Real
refactor candidates are usually 90% identical, so this tool normalises the body
(identifiers/constants folded), buckets candidates by size and shared names, then
reports pairs above a similarity threshold.

Usage: python scripts/metrics/duplication.py [--threshold 0.85] [--min-lines 6]
"""

from __future__ import annotations

import argparse
import ast
import difflib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "inv_trend"


def normalise(node: ast.AST) -> tuple[list[str], set[str], int]:
    """Return (token sequence with names folded, raw names, body line count)."""
    names: set[str] = set()
    tokens: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
            tokens.append("NAME")
        elif isinstance(child, ast.Attribute):
            tokens.append("ATTR")
        elif isinstance(child, ast.Constant):
            tokens.append("CONST")
        elif isinstance(child, ast.Call):
            tokens.append("CALL")
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tokens.append("FUNC")
    return tokens, names, len(getattr(node, "body", []) or [])


def collect(min_lines: int) -> list[dict]:
    items = []
    for path in sorted(SRC.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            tokens, names, body_lines = normalise(node)
            if body_lines < min_lines or len(tokens) < 12:
                continue
            items.append({
                "where": f"{path.relative_to(SRC.parent.parent).as_posix()}:{node.lineno}:{node.name}",
                "tokens": tokens,
                "names": names,
                "size": len(tokens),
            })
    return items


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold", type=float, default=0.85)
    parser.add_argument("--min-lines", type=int, default=6)
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    items = collect(args.min_lines)
    pairs = []
    for i, left in enumerate(items):
        for right in items[i + 1 :]:
            if abs(left["size"] - right["size"]) > max(4, left["size"] * 0.25):
                continue
            shared = len(left["names"] & right["names"])
            if shared < max(2, int(min(len(left["names"]), len(right["names"])) * 0.5)):
                continue
            ratio = difflib.SequenceMatcher(None, left["tokens"], right["tokens"]).ratio()
            if ratio >= args.threshold:
                pairs.append((ratio, left["where"], right["where"]))

    pairs.sort(reverse=True)
    print(f"functions scanned: {len(items)}  near-duplicate pairs (>= {args.threshold:.2f}): {len(pairs)}")
    for ratio, a, b in pairs[: args.limit]:
        print(f"{ratio:.3f}  {a}\n       {b}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
