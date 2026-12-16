"""Generate the public-surface trim list (no code changes).

Reads the metric tool's model and classifies every public symbol that has no
consumer anywhere in src/tests/scripts into an actionable recommendation.
"""
import ast
import collections
import sys
from pathlib import Path

if any(arg in {"-h", "--help"} for arg in sys.argv[1:]):
    # 这个脚本没有参数解析；此前 --help 会直接执行并覆写文档与 CSV。
    print(__doc__)
    raise SystemExit(0)

sys.path.insert(0, 'scripts/metrics')
import architecture as A  # noqa: E402  (sys.path 需先注入)

repo = Path('.').resolve()
A.EXTERNAL_CONSUMER_ROOTS = (repo / 'tests', repo / 'scripts')
root = repo / 'src' / 'inv_trend'
data = A.collect(root)
ext, pub = data['external_consumers'], data['symbol_consumers']

def exported(path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == '__all__' for t in node.targets
        ):
            try:
                return set(ast.literal_eval(node.value))
            except Exception:
                return set()
    return set()

doc_text = ''
for candidate in ('README.md', 'REBUILD.md'):
    p = repo / candidate
    if p.is_file():
        doc_text += p.read_text(encoding='utf-8', errors='replace')
SELF_REPORT = repo / 'docs' / '重构v2' / '公开面收缩清单_v1.md'
for p in (repo / 'docs').rglob('*.md'):
    if p.resolve() == SELF_REPORT.resolve():
        # 本文件是"裁定依据"本身，它含有符号名会导致自我指涉的漂移，必须排除
        continue
    doc_text += p.read_text(encoding='utf-8', errors='replace')

ENTRY = {'main', 'build_arg_parser', 'parse_args'}

# 包 __init__ 的再导出：符号自己没有仓库内消费者，但包壳把它作为公开 API 卖出去了。
# 这类符号不是"死代码"，而是"公开壳的另一端"，必须单列成一条判据（否则会被误判为可改私有）。
reexported: set[tuple[str, str]] = set()
for mod, path in data['modules'].items():
    if path.name != '__init__.py':
        continue
    # 包壳自己的模块名就是包名，所以 level==1 的相对导入直接以它为基准；
    # 这里不能复用 A.resolve_relative（它在 __init__ 场景会把最后一段包名吃掉）。
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if not isinstance(node, ast.ImportFrom):
            continue
        parts = mod.split('.')
        base = '.'.join(parts[: len(parts) - (node.level - 1)]) if node.level > 1 else mod
        target = f"{base}.{node.module}" if node.module else base
        if target not in data['modules']:
            continue
        for alias in node.names:
            if alias.name == '*':
                continue
            if f"{target}.{alias.name}" in data['modules']:
                continue  # 这是子模块对象，不是再导出的符号
            reexported.add((target, alias.name))

rows = []
for mod, path in data['modules'].items():
    allnames = exported(path)
    for sym in sorted(data['definitions'].get(mod, ())):
        if sym.startswith('_'):
            continue
        if pub.get((mod, sym)) or ext.get((mod, sym)):
            continue
        if sym in allnames:
            verdict, why = '保留（在 __all__）', '模块声明为公开 API'
        elif (mod, sym) in reexported:
            verdict, why = '保留（包 __init__ 再导出）', '包壳把它当公开 API 再导出'
        elif sym in ENTRY or mod.rsplit('.', 1)[-1] in {'__main__'}:
            verdict, why = '保留（脚本入口）', '作为脚本运行时使用，无人 import'
        elif sym in doc_text:
            verdict, why = '保留（文档提及）', 'README/docs 中被引用'
        else:
            verdict, why = '建议改私有', '全仓无引用、非 __all__、非入口、文档未提及'
        rows.append((mod.replace('inv_trend.', ''), sym, verdict, why))


MARK_BEGIN = "<!-- SURFACE:BEGIN -->"
MARK_END = "<!-- SURFACE:END -->"


def render_markdown(rows: list[tuple[str, str, str, str]]) -> str:
    """The classification block is generated so the decision basis cannot go stale."""

    import collections

    total = len(rows)
    counts = collections.Counter(r[2] for r in rows)
    private_now = counts.get("建议改私有", 0)
    lines = [
        MARK_BEGIN,
        f"共 **{total}** 个\"全仓无引用\"的公开符号（由 scripts/metrics/public_surface.py 生成，勿手改）：",
        "",
        "| 结论 | 数量 | 判据 |",
        "|---|---|---|",
        f"| 保留（在 __all__ 中） | {counts.get('保留（在 __all__）', 0)} | 模块自己声明为公开 API |",
        f"| 保留（文档提及） | {counts.get('保留（文档提及）', 0)} | README / REBUILD / docs 中按名字出现 |",
        f"| 保留（包 __init__ 再导出） | {counts.get('保留（包 __init__ 再导出）', 0)} | 包壳 __init__ 明确再导出，改私有会断公开 API |",
        f"| 保留（脚本入口） | {counts.get('保留（脚本入口）', 0)} | main / build_arg_parser 等，作为脚本运行时用 |",
        f"| **建议改私有** | **{private_now}** | 无引用、不在 __all__、非入口、文档未提及 |",
        "",
        f"即：**真正可裁定的是 {private_now} 个**，其余 {total - private_now} 个已有明确理由保留。",
        "",
        "### 建议改私有最集中的模块",
        "",
        "| 模块 | 数量 | 例 |",
        "|---|---|---|",
    ]
    by_mod: dict[str, list[str]] = {}
    for module, symbol, verdict, _ in rows:
        if verdict == "建议改私有":
            by_mod.setdefault(module, []).append(symbol)
    for module, symbols in sorted(by_mod.items(), key=lambda kv: -len(kv[1]))[:10]:
        sample = ", ".join(sorted(symbols)[:5])
        lines.append(f"| {module} | {len(symbols)} | {sample} |")
    lines.append(MARK_END)
    return "\n".join(lines)


def update_doc(doc: Path, rows: list[tuple[str, str, str, str]]) -> None:
    block = render_markdown(rows)
    text = doc.read_text(encoding="utf-8") if doc.is_file() else ""
    if MARK_BEGIN in text and MARK_END in text:
        start = text.index(MARK_BEGIN)
        end = text.index(MARK_END) + len(MARK_END)
        text = text[:start] + block + text[end:]
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    doc.write_text(text, encoding="utf-8")


rows.sort(key=lambda r: (r[2], r[0], r[1]))
doc = Path('docs/重构v2/公开面收缩清单_v1.md')
out = Path('artifacts/metrics/公开面收缩清单_20261120.csv')
out.parent.mkdir(parents=True, exist_ok=True)
doc.parent.mkdir(parents=True, exist_ok=True)
out.write_text(
    "module,symbol,verdict,reason\n" + "\n".join(",".join(r) for r in rows) + "\n",
    encoding="utf-8",
)

counts = collections.Counter(r[2] for r in rows)
print('total dead public symbols:', len(rows))
for verdict, count in counts.most_common():
    print(f'  {verdict}: {count}')
print('\nTop modules by "建议改私有":')
by_mod = collections.Counter(r[0] for r in rows if r[2] == '建议改私有')
for mod, count in by_mod.most_common(12):
    sample = [r[1] for r in rows if r[0] == mod and r[2] == '建议改私有'][:5]
    print(f'  {count:2d} {mod}: {", ".join(sample)}')
update_doc(doc, rows)
print('\nwritten', out, 'and', doc)
