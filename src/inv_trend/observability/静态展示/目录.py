"""Catalog for the fixed HTML showcase pages.

Only presentation metadata lives here.  Data-bearing pages are produced by the
snapshot renderer and remain in ``deliverables/`` at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


GroupId = Literal["trade", "strategy", "overview", "archive"]


@dataclass(frozen=True)
class PageGroup:
    """Presented grouping of the catalog; order defines the index layout."""

    id: GroupId
    title: str
    summary: str
    collapsed: bool = False


@dataclass(frozen=True)
class StaticPage:
    id: str
    title: str
    description: str
    path: str
    kind: Literal["asset", "generated"]
    group: GroupId
    audience: str
    cadence: str


GROUPS: tuple[PageGroup, ...] = (
    PageGroup(
        "trade",
        "交易台",
        "面向执行：触发标的、仓位与可复制票据。",
    ),
    PageGroup(
        "strategy",
        "策略与信号",
        "面向理解：策略逻辑、状态适配矩阵、参数版本与当前信号解释。",
    ),
    PageGroup(
        "overview",
        "市场总览",
        "面向观察：市场环境、标的状态与方向共识，同一份快照。",
    ),
    PageGroup(
        "archive",
        "工程与验收存档",
        "历史证据，非交易信息；默认折叠。",
        collapsed=True,
    ),
)

PAGES: tuple[StaticPage, ...] = (
    StaticPage(
        "pipeline-board",
        "数据管理流水线任务看板",
        "P0–P5 任务的完成状态、证据与验收说明。",
        "数据管理流水线任务看板_v1.html",
        "asset",
        "archive",
        "维护者",
        "一次性归档",
    ),
    StaticPage(
        "audit-report",
        "美股前100指标审计验收汇报",
        "Phase 1 数据口径、审计缺口与回执字段的验收结论。",
        "美股前100指标_审计验收汇报.html",
        "asset",
        "archive",
        "维护者",
        "一次性归档",
    ),
    StaticPage(
        "us-top100",
        "美股前100指标看板",
        "QQQ+SPY 前100去重标的的日线指标快照，由脚本按运行时数据生成。",
        "美股前100指标看板.html",
        "generated",
        "overview",
        "观察",
        "每交易日",
    ),
    StaticPage(
        "us-direction-map",
        "美股前100方向偏度总览",
        "全部参与标的 × 8 个方向系统的投票矩阵、偏度得分与市场分布，由脚本按运行时数据生成。",
        "美股前100方向偏度总览.html",
        "generated",
        "overview",
        "观察",
        "每交易日",
    ),
    StaticPage(
        "us-decision-desk",
        "美股前100投资决策面板",
        "已触发/临近触发/观察三区决策卡：评级、突破触发价与距离、止损位、建议股数、退出通道；含组合风险预算、按上限裁剪的可执行清单与可复制票据，由脚本按运行时数据生成。",
        "美股前100投资决策面板.html",
        "generated",
        "trade",
        "执行",
        "每交易日",
    ),
    StaticPage(
        "us-strategy",
        "美股前100策略与信号",
        "策略逻辑、五态适配矩阵、市场总开关、参数与版本、当前 A/B 级信号的投票与状态证据；由脚本按运行时数据生成。",
        "美股前100策略与信号.html",
        "generated",
        "strategy",
        "理解",
        "每交易日",
    ),
    StaticPage(
        "us-market-thermometer",
        "美股前100市场温度面板",
        "市场温度分、评级分布、波动状态、突破计数与温度历史，回答当前环境是否适合顺趋势交易。",
        "美股前100市场温度面板.html",
        "generated",
        "overview",
        "观察",
        "每交易日",
    ),
)

PAGE_BY_ID = {page.id: page for page in PAGES}

# Single source of truth for generated artefact names.  The generator script,
# the preview-server whitelist and the exporter all derive from this mapping,
# so renaming an output only needs one edit here.
GENERATED_OUTPUT_NAMES = {
    "snapshot_html": "美股前100指标看板.html",
    "direction_html": "美股前100方向偏度总览.html",
    "decision_html": "美股前100投资决策面板.html",
    "thermometer_html": "美股前100市场温度面板.html",
    "strategy_html": "美股前100策略与信号.html",
    "history_json": "市场温度历史.json",
    "data_json": "美股前100指标数据.json",
    "receipt_json": "美股前100指标_回执.json",
}

GENERATED_FILES = frozenset(GENERATED_OUTPUT_NAMES.values())


def pages_in_group(group_id: str) -> tuple[StaticPage, ...]:
    return tuple(page for page in PAGES if page.group == group_id)


def get_page(page_id: str) -> StaticPage:
    try:
        return PAGE_BY_ID[page_id]
    except KeyError as exc:
        raise KeyError(f"unknown page id: {page_id}") from exc
