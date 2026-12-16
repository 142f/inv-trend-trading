"""打包数据声明：包内每个 .sql/.yaml/.css/.js 都必须被 package-data 覆盖。

回归背景：2026-11-21 把 结构化存储_v3 从 storage 移到 infra 时，schema 文件
`数据结构_v3.sql` 一起搬走，但 pyproject 里只有 `"inv_trend.storage" = ["*.sql"]`
——装出来的 wheel 会缺 schema，UnifiedStore 在别人机器上直接起不来。单测发现不了，
只有对照 pyproject 检查才发现。本文件把这个检查固定下来。
"""

from __future__ import annotations

import fnmatch
from pathlib import Path

import pytest

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.10 needs the tomli backport
    tomllib = pytest.importorskip("tomli", reason="Python 3.10 需要 tomli 读取 pyproject")

REPO = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO / "src" / "inv_trend"
DATA_SUFFIXES = {".sql", ".yaml", ".yml", ".css", ".js"}


def _declared_package_data() -> dict[str, list[str]]:
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["setuptools"]["package-data"]


def _is_declared(relative: Path, declared: dict[str, list[str]]) -> bool:
    parts = list(relative.parts)
    for depth in range(len(parts) - 1, 0, -1):
        package = "inv_trend." + ".".join(parts[:depth])
        name = "/".join(parts[depth:])
        if any(fnmatch.fnmatch(name, pattern) for pattern in declared.get(package, [])):
            return True
    return False


def test_every_packaged_data_file_is_declared():
    declared = _declared_package_data()
    candidates = [
        path for path in PACKAGE_ROOT.rglob("*")
        if path.is_file() and path.suffix.lower() in DATA_SUFFIXES
    ]
    assert candidates, "没有找到任何包内数据文件，检查扫描路径"

    undeclared = [
        path.relative_to(PACKAGE_ROOT).as_posix()
        for path in candidates
        if not _is_declared(path.relative_to(PACKAGE_ROOT), declared)
    ]
    assert undeclared == [], (
        "以下包内数据文件没有在 pyproject [tool.setuptools.package-data] 中声明，"
        f"装出来的 wheel 会缺文件：{undeclared}"
    )


def test_unified_store_schema_ships_with_its_module():
    """schema 必须和读取它的模块同目录，且该目录的 *.sql 已被声明。"""

    from inv_trend.infra import 结构化存储_v3 as store

    schema = Path(store.__file__).with_name("数据结构_v3.sql")
    assert schema.is_file(), "统一存储的 schema 必须与模块同目录"
    assert schema.read_text(encoding="utf-8").strip(), "schema 不能为空"

    declared = _declared_package_data()
    package = "inv_trend." + Path(store.__file__).parent.name
    assert "*.sql" in declared.get(package, []), f"{package} 必须声明 *.sql 为包数据"
