"""全模块导入冒烟：任何模块的导入期错误都应当在这里暴露，而不是等某个脚本偶然跑到。"""

from __future__ import annotations

import importlib
import pkgutil

import inv_trend


def test_every_package_module_imports_without_error():
    modules = sorted(
        module.name
        for module in pkgutil.walk_packages(inv_trend.__path__, prefix="inv_trend.")
    )
    assert len(modules) > 300, f"walk_packages 只找到 {len(modules)} 个模块，检查包布局"

    failures: list[str] = []
    for name in modules:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - 冒烟测试要把所有导入期异常抓全
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
    assert failures == [], "存在导入期失败的模块：\n" + "\n".join(failures)
