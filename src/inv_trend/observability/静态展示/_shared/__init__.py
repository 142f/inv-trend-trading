"""Rebuilt static station skeleton.

This package is independent from the legacy showcase renderers: it owns its own
design tokens, components, shell, runtime assets and route registry.  The old
``公共.py`` palette and the seven pinned report pages are untouched.
"""

from .tokens import (
    BREAKPOINTS,
    DARK_TOKENS,
    FONTS,
    LIGHT_TOKENS,
    RADII,
    SPACING,
    breakpoint,
    render_css_variables,
)
from . import components
from .manifest import NAV_ORDER, ROUTES, SKELETON_ID, SKELETON_TITLE, implemented_routes, route_label
from .preview import render_skeleton_page
from .shell import embed_json, render_shell

__all__ = [
    "BREAKPOINTS",
    "DARK_TOKENS",
    "FONTS",
    "LIGHT_TOKENS",
    "RADII",
    "SPACING",
    "breakpoint",
    "render_css_variables",
    "components",
    "NAV_ORDER",
    "ROUTES",
    "SKELETON_ID",
    "SKELETON_TITLE",
    "implemented_routes",
    "route_label",
    "render_skeleton_page",
    "embed_json",
    "render_shell",
]
