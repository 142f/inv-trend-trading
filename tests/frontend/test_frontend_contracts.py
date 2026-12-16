"""前端契约测试：结构、路由覆盖、无外链依赖、设计令牌、JS 单测执行。"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def read(relative: str) -> str:
    return (FRONTEND / relative).read_text(encoding="utf-8")


class TestStructure:
    def test_required_directories_exist(self) -> None:
        for relative in ("app/core", "app/components", "app/pages", "app/charts", "app/styles", "tests", "app/vendor"):
            assert (FRONTEND / relative).is_dir(), f"缺少目录 {relative}"

    def test_required_pages_exist(self) -> None:
        for page in ("overview", "detail", "kline", "watchlist", "search"):
            assert (FRONTEND / "app/pages" / f"{page}.js").is_file(), f"缺少页面 {page}"

    def test_entry_html_has_lang_charset_and_module_entry(self) -> None:
        html = read("index.html")
        assert 'lang="zh-CN"' in html
        assert 'charset="utf-8"' in html
        assert 'type="module"' in html and "app/main.js" in html
        assert "<noscript>" in html


class TestNoExternalCoupling:
    def test_no_cdn_or_remote_assets(self) -> None:
        offenders = []
        for path in FRONTEND.rglob("*.js"):
            if path.name == "echarts.min.js":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"https?://(?!localhost)", text):
                offenders.append(str(path.relative_to(FRONTEND)))
        for path in FRONTEND.rglob("*.css"):
            text = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"url\(\s*['\"]?https?://", text):
                offenders.append(str(path.relative_to(FRONTEND)))
        assert offenders == [], f"发现外链依赖：{offenders}"

    def test_no_import_of_legacy_static_pages(self) -> None:
        offenders = []
        for path in FRONTEND.rglob("*.js"):
            text = path.read_text(encoding="utf-8", errors="replace")
            if "observability" in text or "静态展示" in text:
                offenders.append(str(path.relative_to(FRONTEND)))
        assert offenders == [], f"新前端不得引用旧页面实现：{offenders}"

    def test_every_relative_import_resolves(self) -> None:
        missing = []
        pattern = re.compile(r'from\s+"(\.[^"]+)"')
        for path in FRONTEND.rglob("*.js"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for target in pattern.findall(text):
                resolved = (path.parent / target).resolve()
                if not resolved.is_file():
                    missing.append(f"{path.relative_to(FRONTEND)} -> {target}")
        assert missing == []


class TestDesignTokens:
    def test_light_and_dark_themes_defined(self) -> None:
        css = read("app/styles/tokens.css")
        assert ':root[data-theme="dark"]' in css
        assert ':root[data-theme="light"]' in css

    def test_core_tokens_present(self) -> None:
        css = read("app/styles/tokens.css")
        for token in ("--font-sans", "--sp-1", "--radius-md", "--up:", "--down:", "--bg-canvas", "--text-primary"):
            assert token in css, f"缺少设计令牌 {token}"

    def test_responsive_breakpoints_documented(self) -> None:
        css = read("app/styles/layout.css")
        for width in ("480", "768", "1024"):
            assert width in css, f"缺少断点 {width}"

    def test_motion_reduction_respected(self) -> None:
        assert "prefers-reduced-motion" in read("app/styles/base.css")


class TestAccessibility:
    def test_nav_marks_current_page(self) -> None:
        assert 'aria-current' in read("app/components/app-header.js")

    def test_table_headers_are_addressable(self) -> None:
        source = read("app/components/quote-table.js")
        assert 'aria-sort' in source and 'scope: "col"' in source

    def test_search_box_is_labeled(self) -> None:
        assert 'aria-label' in read("app/components/search-box.js")

    def test_freshness_badge_exposes_source(self) -> None:
        source = read("app/components/freshness-badge.js")
        assert "source" in source and "title" in source


@pytest.mark.skipif(shutil.which("node") is None, reason="未安装 node，跳过 JS 单测")
def test_javascript_unit_suite_passes() -> None:
    result = subprocess.run(
        ["node", "--test", "tests/"],
        cwd=str(FRONTEND),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert re.search(r"# pass \d+", result.stdout), result.stdout[-2000:]
    fail = re.search(r"# fail (\d+)", result.stdout)
    assert fail is not None and fail.group(1) == "0", result.stdout[-2000:]
