"""Fixed HTML showcase pages, export helpers and a read-only preview server."""

from .目录 import GROUPS, PAGES, PAGE_BY_ID, PageGroup, StaticPage, get_page, pages_in_group
from .快照看板 import render_snapshot_page
from .衍生品分区 import render_derivatives_partition
from .方向总览 import render_direction_overview
from .决策面板 import render_decision_desk
from .市场温度面板 import render_market_thermometer
from .导出 import ExportResult, export_all, export_page
from .服务 import create_server, render_index, serve

__all__ = [
    "GROUPS",
    "PAGES",
    "PAGE_BY_ID",
    "PageGroup",
    "StaticPage",
    "get_page",
    "pages_in_group",
    "render_snapshot_page",
    "render_derivatives_partition",
    "render_direction_overview",
    "render_decision_desk",
    "render_market_thermometer",
    "ExportResult",
    "export_all",
    "export_page",
    "create_server",
    "render_index",
    "serve",
]
