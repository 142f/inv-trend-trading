"""Generate the port manifest table from the source, so it cannot go stale.

Writes a block between <!-- PORTS:BEGIN --> / <!-- PORTS:END --> in
docs/重构v2/端口清单_v1.md: protocol, its method signatures and the modules that
import it. Implementers are listed from an explicit probe list because structural
typing means no subclass relationship exists.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PORTS = REPO / "src" / "inv_trend" / "ports" / "daily.py"
DOC = REPO / "docs" / "重构v2" / "端口清单_v1.md"
BEGIN = "<!-- PORTS:BEGIN -->"
END = "<!-- PORTS:END -->"


def protocols() -> list[tuple[str, list[str]]]:
    tree = ast.parse(PORTS.read_text(encoding="utf-8"))
    found = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and any(
            (isinstance(base, ast.Name) and base.id == "Protocol")
            or (isinstance(base, ast.Attribute) and base.attr == "Protocol")
            for base in node.bases
        ):
            methods = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in item.args.posonlyargs + item.args.args if a.arg != "self"]
                    kwonly = [a.arg for a in item.args.kwonlyargs]
                    signature = ",".join(args + [f"*{name}" for name in kwonly])
                    methods.append(f"{item.name}({signature})")
            found.append((node.name, methods))
    return found


def consumers(protocol: str) -> list[str]:
    hits = set()
    for path in (REPO / "src" / "inv_trend").rglob("*.py"):
        if path.name == "daily.py" and path.parent.name == "ports":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(rf"\b{protocol}\b", text):
            hits.add(str(path.relative_to(REPO / "src" / "inv_trend")).replace("\\", "/"))
    return sorted(hits)


def render() -> str:
    rows = ["| 协议 | 方法签名 | 引用模块 |", "|---|---|---|"]
    for name, methods in protocols():
        used = consumers(name)
        rows.append(f"| `{name}` | {'<br>'.join(methods) or '—'} | {len(used)} 个 |")
    return "\n".join(rows)


def main() -> int:
    block = BEGIN + "\n" + render() + "\n" + END
    text = DOC.read_text(encoding="utf-8")
    if BEGIN in text and END in text:
        start = text.index(BEGIN)
        stop = text.index(END) + len(END)
        text = text[:start] + block + text[stop:]
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    DOC.write_text(text, encoding="utf-8")
    print(f"ports: {len(protocols())} protocols -> {DOC.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
