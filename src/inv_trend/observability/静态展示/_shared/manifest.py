"""Route and navigation registry for the rebuilt static station.

This is independent of the legacy showcase ``目录.py`` catalogue: the legacy
catalogue pins seven generated report files and is covered by existing tests,
while this registry describes the *new* station's client-side routes.  Register
a route here only when its renderer exists; the skeleton stage registers the
route table without any business page implementation.
"""

from __future__ import annotations

from typing import Final

# route id -> (label shown in navigation, whether it is implemented yet)
ROUTES: Final[dict[str, tuple[str, bool]]] = {
    "overview": ("行情总览", False),
    "symbol": ("个股详情", False),
    "charts": ("K线与技术指标", False),
    "watchlist": ("自选股", False),
    "search": ("搜索", False),
}

NAV_ORDER: Final[tuple[str, ...]] = (
    "overview",
    "symbol",
    "charts",
    "watchlist",
    "search",
)

SKELETON_ID: Final[str] = "station-skeleton"
SKELETON_TITLE: Final[str] = "静态站骨架预览"


def implemented_routes() -> tuple[str, ...]:
    """Return the routes whose renderers are ready for use."""

    return tuple(name for name in NAV_ORDER if ROUTES[name][1])


def route_label(name: str) -> str:
    """Return the Chinese navigation label for a declared route."""

    return ROUTES[name][0]
