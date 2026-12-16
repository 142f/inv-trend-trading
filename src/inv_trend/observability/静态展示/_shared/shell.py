"""Page shell assembler for the rebuilt static station.

Two output modes are supported:

* ``inline_assets=True`` (default) produces one self-contained HTML document,
  preserving the offline-auditable property of the existing showcase pages.
* ``inline_assets=False`` links the shared CSS/JS files, which is convenient
  during development because a resource edit needs no page regeneration.

Design tokens are always injected from ``tokens.py`` in both modes so the
palette has a single source of truth.  The shell never imports or reuses any
renderer from the legacy showcase package.
"""

from __future__ import annotations

import json
from importlib import resources

import inv_trend.observability.静态展示._shared.components as c
from .manifest import NAV_ORDER, ROUTES
from .tokens import render_css_variables


def embed_json(value: object) -> str:
    """Serialize payload for an inline ``<script>`` without closing the tag."""

    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _asset(name: str) -> str:
    package = resources.files(__package__)
    return package.joinpath("assets", *name.split("/")).read_text(encoding="utf-8")


def _nav_items() -> tuple[tuple[str, str], ...]:
    return tuple((route, ROUTES[route][0]) for route in NAV_ORDER if route in ROUTES)


def render_shell(
    *,
    title: str,
    page_id: str,
    body: str,
    data: object | None = None,
    meta: dict[str, object] | None = None,
    current: str = "",
    inline_assets: bool = True,
    routes_init: bool = True,
    page_script: str = "",
) -> str:
    """Assemble a complete station page from components and shared assets.

    ``page_script`` runs after the runtime is loaded and routes are registered
    but before the router starts, so page code can safely call ``Station.*``.
    """

    head_assets = (
        "<style>\n" + render_css_variables() + "\n" + _asset("theme.css") + "\n</style>"
        if inline_assets
        else "<style>\n" + render_css_variables() + "\n</style>"
        '<link rel="stylesheet" href="_shared/assets/theme.css">'
    )

    header_html = c.header(current=current, nav_items=_nav_items(), meta=meta)
    payload = (
        '<script id="app-data" type="application/json">' + embed_json(data or {}) + "</script>"
    )
    route_meta = (
        '<script id="app-routes" type="application/json">'
        + embed_json({name: ROUTES[name][0] for name in NAV_ORDER})
        + "</script>"
    ) if routes_init else ""

    if inline_assets:
        scripts = (
            "<script>\n" + _asset("vendor/echarts.min.js") + "\n</script>"
            "<script>\n" + _asset("app.js") + "\n</script>"
        )
    else:
        scripts = (
            '<script src="_shared/assets/vendor/echarts.min.js"></script>'
            '<script src="_shared/assets/app.js"></script>'
        )

    init = "<script>\nStation.theme.init();\n</script>" if routes_init else ""
    page_init = "<script>\n" + page_script + "\n</script>" if page_script else ""
    start = (
        "<script>\n"
        "Station.router.start(document.getElementById('route-outlet'));\n"
        "</script>"
    ) if routes_init else ""

    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN" data-theme="light">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light dark">\n'
        f"<title>{c.esc(title)}</title>\n"
        + head_assets
        + "\n</head>\n<body>\n"
        '<div class="station" data-page="' + c.esc(page_id) + '">\n'
        + header_html
        + '<main class="station-main">' + body + "</main>\n"
        + c.footer()
        + "\n</div>\n"
        + payload
        + route_meta
        + scripts
        + init
        + page_init
        + start
        + "\n</body>\n</html>\n"
    )
