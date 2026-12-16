"""Repeatable architecture metrics for src/inv_trend (stdlib only).

Emits JSON so every refactor step can be compared against a baseline:
module dependency graph, import cycles, fan-in/fan-out, layer violations,
public-symbol utilisation/reuse, duplicate function clusters and LOC.

Usage:  python scripts/metrics/architecture.py [--json path] [--quiet]
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = "inv_trend"

# Declared layer order: lower index may be imported by higher index, never the reverse.
LAYER_ORDER = (
    "domain",
    "core",
    "ports",
    "infra",
    "data",
    "storage",
    "application",
    "adapters",
    "integrations",
    "notifications",
    "observability",
    "monitoring",
    "webapi",
    "cli",
    "config",
)
# Roots outside the package that may consume its public symbols.
EXTERNAL_CONSUMER_ROOTS: tuple[Path, ...] = ()

# Layers allowed to be imported by anyone (shared vocabulary / configuration).
# "root" is the inv_trend/__init__ facade, re-exporting public entry points.
LAYER_EXEMPT_ROOTS = {"config", "root"}


def iter_modules(root: Path):
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        yield path


def module_name(root: Path, path: Path) -> str:
    rel = path.relative_to(root.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def top_package(name: str) -> str:
    parts = name.split(".")
    if len(parts) >= 2 and parts[0] == PACKAGE:
        return parts[1]
    if parts[0] == PACKAGE:
        return "root"
    return parts[0]


def resolve_relative(name: str, node: ast.ImportFrom, packages: frozenset[str] = frozenset()) -> str | None:
    if not node.level:
        return node.module
    base = name.split(".")
    # A package __init__ is itself the package: "from .x import y" resolves inside it,
    # so the trailing segment must NOT be dropped (doing so mis-attributes every edge
    # and symbol reference coming out of an __init__.py).
    if name in packages:
        trimmed = base if node.level == 1 else base[: len(base) - (node.level - 1)]
        return ".".join([*trimmed, node.module]) if node.module else ".".join(trimmed)
    if not name.endswith("__init__") and base[-1] == "__init__":
        base.pop()
    depth = node.level
    # A module "a.b.c" importing ".".x resolves inside package "a.b".
    package_parts = base[: len(base) - 1]
    if len(package_parts) < depth - (0 if name.endswith("__init__") else 1):
        return None
    trimmed = package_parts[: len(package_parts) - (depth - 1)] if depth > 1 else package_parts
    if depth == 1:
        trimmed = package_parts
    if node.module:
        return ".".join([*trimmed, node.module])
    return ".".join(trimmed) if trimmed else None


def collect(root: Path):
    modules: dict[str, Path] = {}
    trees: dict[str, ast.Module] = {}
    source_text: dict[str, str] = {}
    for path in iter_modules(root):
        name = module_name(root, path)
        modules[name] = path
        text = path.read_text(encoding="utf-8")
        source_text[name] = text
        trees[name] = ast.parse(text, filename=str(path))

    packages = frozenset(m for m, path in modules.items() if path.name == "__init__.py")

    imports: dict[str, set[str]] = defaultdict(set)
    type_only_edges: set[tuple[str, str]] = set()
    deferred_edges: set[tuple[str, str]] = set()
    symbol_refs: dict[tuple[str, str], set[str]] = defaultdict(set)
    definitions: dict[str, set[str]] = defaultdict(set)
    bodies: dict[str, list[str]] = defaultdict(list)
    loc: dict[str, int] = {}

    def _deferred_nodes(tree: ast.Module) -> set[int]:
        """Node ids inside a function/method body: imported only when called."""
        deferred: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in node.body:
                    for inner in ast.walk(child):
                        deferred.add(id(inner))
        return deferred

    def _type_only_nodes(tree: ast.Module) -> set[int]:
        """Node ids inside an "if TYPE_CHECKING:" block: no runtime import edge."""
        guarded: set[int] = set()

        def is_type_checking(test: ast.expr) -> bool:
            if isinstance(test, ast.Name):
                return test.id == "TYPE_CHECKING"
            if isinstance(test, ast.Attribute):
                return test.attr == "TYPE_CHECKING"
            return False

        for node in ast.walk(tree):
            if isinstance(node, ast.If) and is_type_checking(node.test):
                for child in node.body:
                    for inner in ast.walk(child):
                        guarded.add(id(inner))
        return guarded

    for name, tree in trees.items():
        loc[name] = len(source_text[name].splitlines())
        type_only = _type_only_nodes(tree)
        deferred = _deferred_nodes(tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definitions[name].add(node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                body = node.body
                if len(body) < 3:
                    continue
                text = "\n".join(ast.dump(ast.Module(body=body, type_ignores=[]), annotate_fields=True, include_attributes=False).split())
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
                bodies[digest].append(name + ":" + node.name)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(PACKAGE):
                        # Import edges are tiered, but the symbol reference below counts
                        # in every tier: a deferred import is still a real consumer.
                        if id(node) in type_only:
                            type_only_edges.add((name, alias.name))
                        elif id(node) in deferred:
                            deferred_edges.add((name, alias.name))
                        else:
                            imports[name].add(alias.name)
                        if alias.asname:
                            symbol_refs[(name, alias.asname)] = {"::module::" + alias.name}
            elif isinstance(node, ast.ImportFrom):
                target = resolve_relative(name, node, packages)
                if not target or not target.startswith(PACKAGE):
                    continue
                if id(node) in type_only:
                    type_only_edges.add((name, target))
                elif id(node) in deferred:
                    deferred_edges.add((name, target))
                else:
                    imports[name].add(target)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    symbol_refs[(name, alias.name)].add(target)
            elif isinstance(node, ast.Attribute):
                pass

    # Attribute access on module objects: import m as m2 -> m2.sym, and
    # "from pkg import submodule" -> submodule.sym (the local name is a module).
    for name, tree in trees.items():
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(PACKAGE):
                        aliases[alias.asname or alias.name.split(".")[0]] = alias.name
            elif isinstance(node, ast.ImportFrom):
                base = resolve_relative(name, node, packages)
                if not base or not base.startswith(PACKAGE):
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    candidate = f"{base}.{alias.name}"
                    if candidate in modules:
                        aliases[alias.asname or alias.name] = candidate
        if not aliases:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                base = aliases.get(node.value.id)
                if base:
                    symbol_refs[(name, node.attr)].add(base)

    # normalise module targets to existing modules (or their package __init__)
    def known(target: str) -> str | None:
        if target in modules:
            return target
        init = target + ".__init__"
        if init in modules:
            return init
        probe = target
        while probe:
            if probe in modules:
                return probe
            if probe + ".__init__" in modules:
                return probe + ".__init__"
            probe = probe.rsplit(".", 1)[0] if "." in probe else ""
        return None

    edges: dict[str, set[str]] = defaultdict(set)
    unresolved: dict[str, list[str]] = defaultdict(list)
    for name, targets in imports.items():
        for target in targets:
            hit = known(target)
            if hit is None:
                unresolved[name].append(target)
                continue
            if hit != name:
                edges[name].add(hit)

    symbol_consumers: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (consumer, symbol), targets in symbol_refs.items():
        for target in targets:
            hit = known(target)
            if hit and hit != consumer:
                symbol_consumers[(hit, symbol)].add(consumer)

    # Consumers outside the package (tests / scripts) tell "dead code" apart from
    # "public API used only by callers outside src".
    external_consumers: dict[tuple[str, str], set[str]] = defaultdict(set)
    for extra_root in EXTERNAL_CONSUMER_ROOTS:
        if not extra_root.exists():
            continue
        for path in sorted(extra_root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            label = path.relative_to(extra_root.parents[0]).as_posix()
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:
                continue
            aliases = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(PACKAGE):
                            if alias.asname:
                                aliases[alias.asname] = alias.name
                            else:
                                aliases[alias.name.split(".")[0]] = alias.name
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    if not node.module.startswith(PACKAGE):
                        continue
                    hit_target = known(node.module)
                    if not hit_target:
                        continue
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        external_consumers[(hit_target, alias.name)].add(label)
                        # "from pkg import submodule" binds a module object: later
                        # "submodule.sym" accesses must count as a real consumer too.
                        candidate = f"{node.module}.{alias.name}"
                        if candidate in modules:
                            aliases[alias.asname or alias.name] = candidate
            if aliases:
                for node in ast.walk(tree):
                    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                        base = aliases.get(node.value.id)
                        if base:
                            hit_target = known(base)
                            if hit_target:
                                external_consumers[(hit_target, node.attr)].add(label)

    return {
        "external_consumers": external_consumers,
        "type_only_edges": type_only_edges,
        "deferred_edges": deferred_edges,
        "modules": modules,
        "edges": edges,
        "unresolved": unresolved,
        "definitions": definitions,
        "symbol_consumers": symbol_consumers,
        "bodies": bodies,
        "loc": loc,
        "trees": trees,
    }


def strongly_connected(edges: dict[str, set[str]], nodes: list[str]) -> list[list[str]]:
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: dict[str, bool] = {}
    stack: list[str] = []
    result: list[list[str]] = []
    counter = [0]

    def visit(node: str) -> None:
        index[node] = low[node] = counter[0]
        counter[0] += 1
        stack.append(node)
        on_stack[node] = True
        for nxt in sorted(edges.get(node, ())):
            if nxt not in index:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif on_stack.get(nxt):
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            component = []
            while True:
                item = stack.pop()
                on_stack[item] = False
                component.append(item)
                if item == node:
                    break
            result.append(sorted(component))

    for node in sorted(nodes):
        if node not in index:
            visit(node)
    return [c for c in result if len(c) > 1]


def main(argv: list[str] | None = None) -> int:
    global EXTERNAL_CONSUMER_ROOTS
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    repo = Path(__file__).resolve().parents[2]
    src = repo / "src"
    root = src / PACKAGE
    EXTERNAL_CONSUMER_ROOTS = (repo / "tests", repo / "scripts")
    data = collect(root)
    modules = data["modules"]
    edges = data["edges"]

    fan_out = {name: len(edges.get(name, ())) for name in modules}
    fan_in: dict[str, int] = defaultdict(int)
    for name, targets in edges.items():
        for target in targets:
            fan_in[target] += 1

    cycles = strongly_connected(edges, list(modules))
    package_edges: dict[str, set[str]] = defaultdict(set)
    for name, targets in edges.items():
        for target in targets:
            source_layer, target_layer = top_package(name), top_package(target)
            if source_layer != target_layer:
                package_edges[source_layer].add(target_layer)
    package_cycles = strongly_connected(package_edges, sorted({top_package(n) for n in modules}))

    violations = []
    rank = {layer: position for position, layer in enumerate(LAYER_ORDER)}
    for source_layer, targets in package_edges.items():
        for target_layer in targets:
            if target_layer in LAYER_EXEMPT_ROOTS or source_layer in LAYER_EXEMPT_ROOTS:
                continue
            if target_layer not in rank or source_layer not in rank:
                violations.append({"from": source_layer, "to": target_layer, "reason": "unknown layer"})
                continue
            if rank[target_layer] > rank[source_layer]:
                violations.append({"from": source_layer, "to": target_layer, "reason": "upward dependency"})

    public_symbols = 0
    used_symbols = 0
    shared_symbols = 0
    used_all = 0
    shared_all = 0
    unused = []
    external = data.get("external_consumers", {})
    for name, names in data["definitions"].items():
        for symbol in names:
            if symbol.startswith("_"):
                continue
            public_symbols += 1
            consumers = data["symbol_consumers"].get((name, symbol), set())
            all_consumers = consumers | external.get((name, symbol), set())
            if consumers:
                used_symbols += 1
                if len(consumers) >= 2:
                    shared_symbols += 1
            if all_consumers:
                used_all += 1
                if len(all_consumers) >= 2:
                    shared_all += 1
            else:
                unused.append(name + ":" + symbol)

    reuse_by_loc = 0
    for name, lines in data["loc"].items():
        if fan_in.get(name, 0) >= 2:
            reuse_by_loc += lines

    # Package-level coupling: Ca/Ce/I plus LOC, so stage-7 can compare like for like.
    pkg_ce: dict[str, int] = defaultdict(int)
    pkg_ca: dict[str, int] = defaultdict(int)
    for source_pkg, targets in package_edges.items():
        pkg_ce[source_pkg] = len(targets)
    for source_pkg, targets in package_edges.items():
        for target_pkg in targets:
            pkg_ca[target_pkg] += 1
    pkg_loc: dict[str, int] = defaultdict(int)
    pkg_modules: dict[str, int] = defaultdict(int)
    for name, lines in data["loc"].items():
        pkg_loc[top_package(name)] += lines
        pkg_modules[top_package(name)] += 1
    packages_section = {
        pkg: {
            "modules": pkg_modules.get(pkg, 0),
            "loc": pkg_loc.get(pkg, 0),
            "ce": pkg_ce.get(pkg, 0),
            "ca": pkg_ca.get(pkg, 0),
            "instability": round(
                pkg_ce.get(pkg, 0) / (pkg_ce.get(pkg, 0) + pkg_ca.get(pkg, 0)), 3
            )
            if (pkg_ce.get(pkg, 0) + pkg_ca.get(pkg, 0))
            else 0.0,
        }
        for pkg in sorted({top_package(n) for n in modules})
    }

    duplicate = {k: v for k, v in data["bodies"].items() if len(v) > 1}
    total_loc = sum(data["loc"].values())
    total_files = len(modules)
    cross_layer = sum(len(t) for t in package_edges.values())

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "package": PACKAGE,
        "totals": {
            "modules": total_files,
            "source_loc": total_loc,
            "internal_edges": sum(len(t) for t in edges.values()),
            "cross_layer_edges": cross_layer,
            "packages": len({top_package(n) for n in modules}),
        },
        "coupling": {
            "avg_fan_out": round(sum(fan_out.values()) / max(1, len(fan_out)), 3),
            "avg_fan_in": round(sum(fan_in.values()) / max(1, len(modules)), 3),
            "max_fan_in": sorted(fan_in.items(), key=lambda kv: -kv[1])[:10],
            "max_fan_out": sorted(fan_out.items(), key=lambda kv: -kv[1])[:10],
            "isolation_index_avg": round(
                sum(
                    (fan_out.get(n, 0) / (fan_out.get(n, 0) + fan_in.get(n, 0)))
                    for n in modules
                    if (fan_out.get(n, 0) + fan_in.get(n, 0)) > 0
                )
                / max(1, sum(1 for n in modules if (fan_out.get(n, 0) + fan_in.get(n, 0)) > 0)),
                3,
            ),
        },
        "type_only_edges": sorted(data.get("type_only_edges", ())),
        "deferred_edges": sorted(data.get("deferred_edges", ())),
        "cycles": {
            "module_cycles": cycles,
            "module_cycle_count": len(cycles),
            "package_cycles": package_cycles,
            "package_cycle_count": len(package_cycles),
        },
        "layering": {
            "layer_order": list(LAYER_ORDER),
            "violations": violations,
            "violation_count": len(violations),
            "package_edges": {k: sorted(v) for k, v in sorted(package_edges.items())},
        },
        "reuse": {
            "public_symbols": public_symbols,
            "referenced_symbols": used_symbols,
            "shared_symbols": shared_symbols,
            "utilisation_rate": round(used_symbols / max(1, public_symbols), 4),
            "reuse_rate": round(shared_symbols / max(1, public_symbols), 4),
            "referenced_symbols_incl_external": used_all,
            "shared_symbols_incl_external": shared_all,
            "utilisation_rate_incl_external": round(used_all / max(1, public_symbols), 4),
            "reuse_rate_incl_external": round(shared_all / max(1, public_symbols), 4),
            "dead_symbols": sorted(set(unused))[:60],
            "dead_symbol_count": len(set(unused)),
            "shared_loc_ratio": round(reuse_by_loc / max(1, total_loc), 4),
            "max_fan_in_modules": sorted(fan_in.items(), key=lambda kv: -kv[1])[:10],
        },
        "packages": packages_section,
        "duplication": {
            "duplicate_clusters": len(duplicate),
            "duplicate_copies": sum(len(v) - 1 for v in duplicate.values()),
            "clusters": [
                {"digest": k, "copies": v[:6], "size": len(v)}
                for k, v in sorted(duplicate.items(), key=lambda kv: -len(kv[1]))[:25]
            ],
        },
        "largest_modules": sorted(
            ({"module": module, "loc": lines} for module, lines in data["loc"].items()), key=lambda x: -x["loc"]
        )[:15],
        "unused_public_symbols_sample": sorted(set(unused))[:40],
        "unused_public_symbol_count": len(set(unused)),
        "unresolved_imports": {k: sorted(set(v)) for k, v in data["unresolved"].items()},
    }

    if not args.quiet:
        print(json.dumps({k: report[k] for k in ("totals", "coupling", "cycles", "reuse", "duplication")}, indent=2, ensure_ascii=False)[:4000])
        print("layering violations:", report["layering"]["violation_count"])
    if args.json:
        target = Path(args.json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        if not args.quiet:
            print("written:", target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
