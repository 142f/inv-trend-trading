"""Reusable HTML components for the rebuilt static station.

Every component escapes all interpolated text and emits semantic labels, so a
screen reader never has to rely on colour alone.  Nothing in this module
imports from the legacy ``公共.py`` renderer.
"""

from __future__ import annotations

from html import escape
from typing import Mapping, Sequence


def esc(value: object) -> str:
    """Escape arbitrary text for HTML interpolation."""

    return escape("" if value is None else str(value), quote=True)


def _brand(label: str = "行情终端", href: str = "#/overview") -> str:
    return f'<a class="station-brand" href="{esc(href)}">{esc(label)}</a>'


def nav(items: Sequence[tuple[str, str]], current: str = "") -> str:
    """Render hash-route navigation items as ``(route_id, label)`` pairs."""

    links = []
    for route, label in items:
        if route == current:
            link = (
                f'<a href="#/{esc(route)}" data-route="{esc(route)}" '
                f'aria-current="page">{esc(label)}</a>'
            )
        else:
            link = f'<a href="#/{esc(route)}" data-route="{esc(route)}">{esc(label)}</a>'
        links.append(link)
    return '<nav class="station-nav" aria-label="主导航">' + "".join(links) + "</nav>"


def _theme_toggle() -> str:
    return (
        '<button type="button" class="btn" data-theme-toggle '
        'aria-label="切换深色模式">深色</button>'
    )


def data_stamp(meta: Mapping[str, object] | None = None) -> str:
    """Render the data-freshness badge required on every station page."""

    header = meta or {}
    cutoff = esc(header.get("data_cutoff") or header.get("as_of") or "—")
    provider = esc(header.get("provider") or "—")
    updated = esc(header.get("generated_at") or "—")
    stale = " station--stale" if header.get("stale") else ""
    return (
        f'<p class="stamp{stale}" role="status" aria-label="数据更新时间">'
        f'<span>数据截止 <b>{cutoff}</b></span>'
        f'<span>来源 <b>{provider}</b></span>'
        f'<span>生成于 <b>{updated}</b></span>'
        f'</p>'
    )


def header(
    *,
    current: str = "",
    label: str = "行情终端",
    nav_items: Sequence[tuple[str, str]] = (),
    meta: Mapping[str, object] | None = None,
) -> str:
    return (
        '<header class="station-header"><div class="station-header__inner">'
        + _brand(label)
        + nav(nav_items, current)
        + '<div class="station-actions">'
        + data_stamp(meta)
        + _theme_toggle()
        + "</div></div></header>"
    )


def footer(note: str = "研究用途，非投资建议") -> str:
    return f'<footer class="station-footer">{esc(note)}</footer>'


def badge(text: object, tone: str = "") -> str:
    """Tone is one of '', 'up', 'down', 'warn' (up=red, down=green in CN)."""

    allowed = {"", "up", "down", "warn"}
    suffix = f" badge--{tone}" if tone in allowed and tone else ""
    return f'<span class="badge{suffix}">{esc(text)}</span>'


def card(title: str, body: str) -> str:
    return (
        '<section class="card">'
        f'<h2 class="card__title">{esc(title)}</h2>{body}</section>'
    )


def kv(pairs: Mapping[str, object]) -> str:
    """Render a definition list; values are escaped."""

    items = "".join(
        f"<div><dt>{esc(key)}</dt><dd>{esc(value)}</dd></div>"
        for key, value in pairs.items()
    )
    return f'<dl class="kv">{items}</dl>'


def table(
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
    *,
    numeric_columns: Sequence[int] = (),
    caption: str = "",
) -> str:
    """Render an accessible data table with optional numeric alignment."""

    head = []
    for index, name in enumerate(headers):
        cls = ' class="num"' if index in numeric_columns else ""
        head.append(f"<th scope=\"col\"{cls}>{esc(name)}</th>")
    body = []
    for row in rows:
        cells = []
        for index, value in enumerate(row):
            cls = ' class="num"' if index in numeric_columns else ""
            cells.append(f"<td{cls}>{esc(value)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    caption_html = f"<caption>{esc(caption)}</caption>" if caption else ""
    return (
        '<div class="tablewrap"><table class="data-table">'
        + caption_html
        + "<thead><tr>" + "".join(head) + "</tr></thead>"
        + "<tbody>" + "".join(body) + "</tbody>"
        + "</table></div>"
    )


def chart_mount(chart_id: str, caption: str = "", *, height: int = 280) -> str:
    """ECharts mount point; the chart is initialised from page JS."""

    label = f'<p class="mount__caption">{esc(caption)}</p>' if caption else ""
    return (
        label
        + f'<div class="mount" data-chart="{esc(chart_id)}" id="{esc(chart_id)}" '
        + f'role="img" aria-label="{esc(caption or chart_id)}" '
        + f'style="min-height:{int(height)}px"></div>'
    )


def alert(text: str) -> str:
    return f'<p class="alert" role="status">{esc(text)}</p>'


def outlet() -> str:
    """Mount node for the hash router."""

    return '<div id="route-outlet" role="region" aria-live="polite"></div>'
