"""只读行情 API（FastAPI）：为 frontend/ 提供快照数据，不触碰交易与执行链路。

create_app 懒导出（PEP 562）：导入本包不得立刻导入 webapi.app，否则 app
反向 "from inv_trend.webapi import service" 会构成导入期循环。
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["create_app"]


def __getattr__(name: str) -> Any:
    if name != "create_app":
        raise AttributeError(f"module ${__name__!r} has no attribute ${name!r}")
    return getattr(import_module("inv_trend.webapi.app"), "create_app")
