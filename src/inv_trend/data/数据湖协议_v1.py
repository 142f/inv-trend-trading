"""数据湖读取契约：lineage / review 只需要这一小组能力，不应直接依赖实现模块。

放在 `data` 层的叶子里（本模块不 import 任何 data 内部模块），因此
`lineage → 本模块`、`review → 本模块` 的依赖不再把 `storage` 实现拖回环里。
``DataLake`` 与 ``DatabaseDataLake`` 都结构性地满足这个协议（无需继承）。
"""

from __future__ import annotations

from typing import Any, Protocol


class LakeView(Protocol):
    """读取/发布侧用到的最小湖能力（对齐 DataLake 的公开方法）。"""

    root: Any
    catalog: Any
    #: 仅 v3 实现挂载（legacy DataLake 没有）；review 只在 v3 路径上读它。
    store: Any

    def _resolve_root_relative(self, relative: Any) -> Any: ...

    def current_version(self, symbol: str, timeframe: str) -> Any: ...

    def curated_version_path(self, symbol: str, timeframe: str, version: str) -> Any: ...

    def _current_catalog_row(self, symbol: str, timeframe: str) -> Any: ...

    def lock(self) -> Any: ...

    def publish_curated(self, *args: Any, **kwargs: Any) -> Any: ...

    def activate_curated(self, *args: Any, **kwargs: Any) -> Any: ...

    def write_frame(self, *args: Any, **kwargs: Any) -> Any: ...

    def write_json(self, *args: Any, **kwargs: Any) -> Any: ...

    def review(self, *args: Any, **kwargs: Any) -> Any: ...
