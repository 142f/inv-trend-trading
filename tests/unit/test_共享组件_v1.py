"""共享渲染组件的可访问性与转义合同（此前 0% 覆盖）。"""

from __future__ import annotations


from inv_trend.observability.静态展示._shared import components as c


def test_esc_escapes_markup_and_none():
    assert c.esc(None) == ""
    assert c.esc('<b>"x"</b>') == "&lt;b&gt;&quot;x&quot;&lt;/b&gt;"
    assert c.esc(0) == "0"


def test_nav_marks_the_current_route_for_assistive_tech():
    html = c.nav([("overview", "总览"), ("desk", "桌面")], current="desk")
    assert 'data-route="overview"' in html
    assert 'aria-current="page"' in html
    assert html.count('aria-current="page"') == 1
    assert html.startswith('<nav class="station-nav" aria-label="主导航">')


def test_nav_escapes_route_and_label():
    html = c.nav([('<script>', "<img onerror=x>")])
    assert "<script>" not in html
    assert "onerror" not in html.replace("&lt;img onerror=x&gt;", "")


def test_data_stamp_shows_cutoff_provider_and_staleness():
    html = c.data_stamp({"data_cutoff": "2026-11-20", "provider": "binance", "generated_at": "2026-11-20T10:00:00Z"})
    assert "数据截止 <b>2026-11-20</b>" in html
    assert "来源 <b>binance</b>" in html
    assert 'role="status"' in html
    assert "station--stale" not in html
    assert "station--stale" in c.data_stamp({"stale": True})


def test_data_stamp_falls_back_to_em_dash_and_escapes():
    html = c.data_stamp({"as_of": "<x>"})
    assert "数据截止 <b>&lt;x&gt;</b>" in html
    assert "来源 <b>—</b>" in html
    assert c.data_stamp(None).count("—") == 3


def test_header_composes_brand_nav_toggle_and_stamp():
    html = c.header(current="desk", label="终端", nav_items=[("desk", "桌面")], meta={"provider": "okx"})
    assert 'class="station-brand"' in html
    assert ">桌面</a>" in html
    assert "data-theme-toggle" in html
    assert "okx" in html
    assert html.startswith("<header") and html.endswith("</header>")


def test_footer_escapes_note():
    assert c.footer() == '<footer class="station-footer">研究用途，非投资建议</footer>'
    assert "&lt;b&gt;" in c.footer("<b>")


def test_badge_only_accepts_known_tones():
    assert c.badge("涨", "up") == '<span class="badge badge--up">涨</span>'
    assert c.badge("跌", "down").count("badge--down") == 1
    assert c.badge("注意", "warn").count("badge--warn") == 1
    assert c.badge("普通") == '<span class="badge">普通</span>'
    assert c.badge("普通", "sideways") == '<span class="badge">普通</span>'


def test_card_puts_body_in_section_with_title():
    html = c.card("标题", "<p>正文</p>")
    assert '<h2 class="card__title">标题</h2>' in html
    assert "<p>正文</p>" in html


def test_kv_escapes_keys_and_values():
    html = c.kv({"a": 1, "b": "<i>"})
    assert "<dt>a</dt><dd>1</dd>" in html
    assert "<dd>&lt;i&gt;</dd>" in html


def test_table_marks_numeric_columns_and_caption():
    html = c.table(["名称", "数值"], [["甲", 1.5]], numeric_columns=(1,), caption="表一")
    assert "<caption>表一</caption>" in html
    assert html.count('class="num"') == 2
    assert '<th scope="col" class="num">数值</th>' in html
    assert 'class="tablewrap"' in html


def test_table_without_caption_still_valid():
    html = c.table(["a"], [[None]])
    assert "<caption>" not in html
    assert "<td></td>" in html


def test_chart_mount_has_accessible_label_and_height():
    html = c.chart_mount("chart-1", height=300)
    assert 'data-chart="chart-1"' in html
    assert 'role="img"' in html
    assert 'aria-label="chart-1"' in html
    assert "min-height:300px" in html
    labelled = c.chart_mount("chart-2", "成交额")
    assert '<p class="mount__caption">成交额</p>' in labelled
    assert 'aria-label="成交额"' in labelled


def test_alert_and_outlet_are_live_regions():
    assert 'role="status"' in c.alert("注意 <b>")
    assert "&lt;b&gt;" in c.alert("注意 <b>")
    assert c.outlet() == '<div id="route-outlet" role="region" aria-live="polite"></div>'
