"""端口清单一致性：兼容壳必须覆盖 ports.daily 的全部协议。

背景：application/daily/ports.py 是历史导入路径的 re-export 壳。曾漏掉
BacktestMetricsPort（阶段4 才发现），本用例把"壳与真源同步"变成可执行断言。
"""

from __future__ import annotations

import inspect

from inv_trend.application.daily import ports as compat_ports
from inv_trend.ports import daily as canonical_ports


def _protocol_names() -> set[str]:
    """本包自己定义的协议；排除 typing.Protocol 自身（它同样带 _is_protocol）。"""

    return {
        name
        for name, value in vars(canonical_ports).items()
        if inspect.isclass(value)
        and getattr(value, "_is_protocol", False)
        and getattr(value, "__module__", "") == canonical_ports.__name__
    }


def test_compat_shim_reexports_every_protocol() -> None:
    canonical = _protocol_names()

    assert canonical, "ports.daily 应至少定义一个协议"
    missing = canonical - set(compat_ports.__all__)
    assert missing == set(), f"兼容壳缺少协议: {sorted(missing)}"


def test_compat_shim_reexports_the_same_objects() -> None:
    for name in _protocol_names():
        assert getattr(compat_ports, name) is getattr(canonical_ports, name)
