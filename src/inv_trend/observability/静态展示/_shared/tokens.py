"""Design tokens for the rebuilt static station.

This module is the single source of truth for colours, typography, spacing,
radii and responsive breakpoints.  ``render_css_variables()`` emits the CSS
custom properties; component styles in ``assets/theme.css`` only consume them.

The station is deliberately independent of the legacy ``公共.py`` palette: it
shares no import, no token and no markup with the previous showcase pages.

Colour convention follows the Chinese market: **up = red, down = green**.
Every semantic colour is also paired with a text label in the components.
"""

from __future__ import annotations

from typing import Final

# Light theme: neutral slate surfaces, blue primary, red/green market semantics.
LIGHT_TOKENS: Final[dict[str, str]] = {
    "--bg": "#ffffff",
    "--surface": "#f8fafc",
    "--surface-2": "#f1f5f9",
    "--border": "#e2e8f0",
    "--border-strong": "#cbd5e1",
    "--text": "#0f172a",
    "--muted": "#64748b",
    "--primary": "#2563eb",
    "--primary-ink": "#ffffff",
    "--primary-soft": "#dbeafe",
    "--up": "#dc2626",
    "--up-soft": "#fee2e2",
    "--down": "#16a34a",
    "--down-soft": "#dcfce7",
    "--warn": "#d97706",
    "--warn-soft": "#fef3c7",
    "--shadow-1": "0 1px 2px rgba(15,23,42,.06)",
    "--shadow-2": "0 8px 24px rgba(15,23,42,.10)",
    "--grid-line": "#e2e8f0",
}

# Dark theme: deep slate surfaces, lighter blue primary, adjusted semantics.
DARK_TOKENS: Final[dict[str, str]] = {
    "--bg": "#0b1120",
    "--surface": "#111827",
    "--surface-2": "#1e293b",
    "--border": "#334155",
    "--border-strong": "#475569",
    "--text": "#e2e8f0",
    "--muted": "#94a3b8",
    "--primary": "#60a5fa",
    "--primary-ink": "#0b1120",
    "--primary-soft": "#1e3a5f",
    "--up": "#f87171",
    "--up-soft": "#4c1d1d",
    "--down": "#4ade80",
    "--down-soft": "#14532d",
    "--warn": "#fbbf24",
    "--warn-soft": "#78350f",
    "--shadow-1": "0 1px 2px rgba(0,0,0,.4)",
    "--shadow-2": "0 8px 24px rgba(0,0,0,.5)",
    "--grid-line": "#334155",
}

FONTS: Final[dict[str, str]] = {
    "--font-sans": (
        '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", '
        '"Microsoft YaHei", "Hiragino Sans GB", sans-serif'
    ),
    "--font-mono": '"SFMono-Regular", Consolas, "Liberation Mono", monospace',
}

SPACING: Final[tuple[int, ...]] = (0, 4, 8, 12, 16, 24, 32, 48, 64)
RADII: Final[dict[str, str]] = {
    "--radius-sm": "6px",
    "--radius-md": "10px",
    "--radius-lg": "14px",
    "--radius-pill": "999px",
}
LAYERS: Final[dict[str, str]] = {
    "--z-sticky": "100",
    "--z-dropdown": "200",
    "--z-modal": "1000",
}

# Mobile-first breakpoints; CSS uses min-width except where explicitly noted.
BREAKPOINTS: Final[dict[str, int]] = {
    "sm": 480,
    "md": 768,
    "lg": 1024,
    "xl": 1280,
}

# Semantic aliases used by Python components and by tests.
UP: Final[str] = LIGHT_TOKENS["--up"]
DOWN: Final[str] = LIGHT_TOKENS["--down"]
WARN: Final[str] = LIGHT_TOKENS["--warn"]


def _block(selector: str, tokens: dict[str, str]) -> str:
    body = "".join(f"  {name}: {value};" for name, value in tokens.items())
    return f"{selector} {{\n{body}\n}}"


def render_css_variables() -> str:
    """Emit the complete custom-property block for both colour schemes."""

    shared = {**FONTS, **RADII, **LAYERS}
    shared.update(
        {f"--sp-{index}": f"{value}px" for index, value in enumerate(SPACING)}
    )
    shared["--fs-xs"] = "11px"
    shared["--fs-sm"] = "12px"
    shared["--fs-md"] = "14px"
    shared["--fs-lg"] = "16px"
    shared["--fs-xl"] = "22px"
    shared["--fs-2xl"] = "30px"
    return "\n".join(
        (
            _block(":root", {**LIGHT_TOKENS, **shared}),
            _block('[data-theme="dark"]', DARK_TOKENS),
            "@media (prefers-color-scheme: dark) {\n"
            + "  :root:not([data-theme=\"light\"]) {\n"
            + "".join(f"    {name}: {value};" for name, value in DARK_TOKENS.items())
            + "\n  }\n}",
        )
    )


def breakpoint(name: str) -> int:
    """Return the pixel width for a declared breakpoint."""

    return BREAKPOINTS[name]
