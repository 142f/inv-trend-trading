"""Contract tests for the rebuilt static-station skeleton."""

from __future__ import annotations

import ast
import re
from importlib import resources
from pathlib import Path

import pytest

from inv_trend.observability.静态展示._shared import (
    BREAKPOINTS,
    DARK_TOKENS,
    LIGHT_TOKENS,
    ROUTES,
    SPACING,
    components as c,
    embed_json,
    render_css_variables,
    render_skeleton_page,
    render_shell,
)

PACKAGE = resources.files("inv_trend.observability.静态展示._shared")


def test_tokens_cover_both_themes_and_cn_market_colors() -> None:
    for token in ("--bg", "--surface", "--text", "--muted", "--border", "--up", "--down"):
        assert token in LIGHT_TOKENS, token
        assert token in DARK_TOKENS, token
    # Chinese convention: up = red family, down = green family.
    assert LIGHT_TOKENS["--up"].lower() == "#dc2626"
    assert LIGHT_TOKENS["--down"].lower() == "#16a34a"


def test_tokens_declare_breakpoints_spacing_and_both_color_schemes() -> None:
    assert BREAKPOINTS == {"sm": 480, "md": 768, "lg": 1024, "xl": 1280}
    assert SPACING == (0, 4, 8, 12, 16, 24, 32, 48, 64)
    css = render_css_variables()
    assert ":root" in css
    assert '[data-theme="dark"]' in css
    assert "prefers-color-scheme: dark" in css
    assert "--sp-8: 64px;" in css


def test_component_css_has_no_duplicate_root_tokens() -> None:
    theme = PACKAGE.joinpath("assets", "theme.css").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", theme, flags=re.S)
    assert not re.search(r":root\s*\{", code)
    assert not re.search(r"\[data-theme", code)


def test_components_escape_all_interpolated_text() -> None:
    html = (
        c.badge("</script><b>x</b>")
        + c.card("<img src=x>", "plain body text")
        + c.table(("<th>",), (("<td>",),))
        + c.kv({"<dt>": "<dd>"})
        + c.data_stamp({"data_cutoff": "</p>"})
    )
    assert "<script>" not in html
    assert "<b>x</b>" not in html
    assert "<img src=x>" not in html
    assert "&lt;/script&gt;" in html


def test_data_stamp_labels_provider_cutoff_and_generated_at() -> None:
    html = c.data_stamp(
        {"data_cutoff": "2026-11-17", "provider": "yahoo_chart", "generated_at": "2026-11-18T00:00:00Z"}
    )
    for text in ("数据截止", "2026-11-17", "来源", "yahoo_chart", "生成于", "数据更新时间"):
        assert text in html, text


def test_shell_inline_mode_is_self_contained_and_escapes_payload() -> None:
    html = render_shell(
        title="测试 <页>",
        page_id="test-page",
        body=c.outlet(),
        data={"symbol": "</script>"},
        meta={"provider": "unit-test"},
    )
    assert "<!DOCTYPE html>" in html
    assert "<title>测试 &lt;页&gt;</title>" in html
    assert "data-page=\"test-page\"" in html
    assert '<link rel="stylesheet"' not in html
    assert 'src="_shared/assets' not in html
    assert "[data-theme=\"dark\"]" in html
    assert "echarts" in html.lower()
    assert "Station.theme.init();" in html
    assert "<\\/script>" in html
    # Six real wrappers: data JSON, route JSON, ECharts, runtime, theme, router.
    assert html.count("</script>") == 6


def test_page_script_runs_after_runtime_and_before_router_start() -> None:
    html = render_shell(
        title="order",
        page_id="order",
        body="<p>ok</p>",
        page_script="PAGE_CODE();",
    )
    assert html.index("Station.theme.init()") < html.index("PAGE_CODE();")
    assert html.index("PAGE_CODE();") < html.index("Station.router.start")


def test_shell_linked_mode_references_shared_assets_without_inlining() -> None:
    html = render_shell(
        title="linked",
        page_id="test-page",
        body="<p>ok</p>",
        inline_assets=False,
    )
    assert '<link rel="stylesheet" href="_shared/assets/theme.css">' in html
    assert '<script src="_shared/assets/vendor/echarts.min.js"></script>' in html
    assert '<script src="_shared/assets/app.js"></script>' in html
    assert "echarts" in html.lower()  # only the src attribute


def test_embed_json_neutralises_closing_tag() -> None:
    encoded = embed_json({"x": "</script><script>alert(1)</script>"})
    assert "<\\/script>" in encoded
    assert "</script>" not in encoded


def test_skeleton_never_imports_the_legacy_shared_module() -> None:
    root = Path(str(PACKAGE))
    banned = {"公共", "BASE_CSS", "BASE_JS", "render_document"}
    violations: list[str] = []
    for source in root.glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[-1] in banned:
                    violations.append(f"{source.name}: {node.module}")
            if isinstance(node, ast.Name) and node.id in banned:
                violations.append(f"{source.name}: {node.id}")
    assert violations == []


def test_route_registry_declares_required_views_without_business_renderers() -> None:
    assert list(ROUTES) == ["overview", "symbol", "charts", "watchlist", "search"]
    assert all(implemented is False for _, implemented in ROUTES.values())
    for label in ("行情总览", "个股详情", "K线与技术指标", "自选股", "搜索"):
        assert label in [name for name, _ in ROUTES.values()]


def test_skeleton_preview_marks_synthetic_data_and_mounts_echarts() -> None:
    html = render_skeleton_page()
    assert "<title>静态站骨架预览</title>" in html
    assert "data-page=\"station-skeleton\"" in html
    assert "合成" in html
    assert "非行情" in html
    assert "data-chart=\"skeleton-chart\"" in html
    assert "Station.router.register" in html
    assert "[data-theme=\"dark\"]" in html


def test_legacy_showcase_catalogue_is_untouched() -> None:
    from inv_trend.observability.静态展示 import PAGES

    assert [page.id for page in PAGES] == [
        "pipeline-board",
        "audit-report",
        "us-top100",
        "us-direction-map",
        "us-decision-desk",
        "us-strategy",
        "us-market-thermometer",
    ]


def test_skeleton_browser_smoke(tmp_path: Path) -> None:
    """Catch runtime ordering errors that static HTML assertions cannot.

    A previous iteration registered routes inside the page body, before the
    runtime was loaded, which produced ``Station is not defined`` and no chart.
    This smoke test keeps that class of defect out of later stages.
    """

    sync_api = pytest.importorskip("playwright.sync_api")
    target = tmp_path / "skeleton.html"
    target.write_text(render_skeleton_page(), encoding="utf-8")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: errors.append(message.text) if message.type == "error" else None,
            )
            page.goto(target.as_uri())
            page.wait_for_timeout(400)
            assert errors == []
            assert page.locator("[data-chart] canvas").count() == 1
            seen = []
            for name in ("overview", "symbol", "charts", "watchlist", "search"):
                page.locator(f'a[data-route="{name}"]').click()
                page.wait_for_timeout(50)
                seen.append(page.locator("#route-outlet").inner_text())
            # Each navigation click must produce a distinct, visible response.
            assert len(set(seen)) == 5
            assert all("路由已就绪" in text for text in seen)
            assert "未注册的路由" not in "".join(seen)
            assert page.locator("html").get_attribute("data-theme") == "light"
            page.locator("[data-theme-toggle]").click()
            assert page.locator("html").get_attribute("data-theme") == "dark"
        finally:
            browser.close()
