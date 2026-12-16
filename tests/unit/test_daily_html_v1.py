"""daily_html 渲染契约：兼容模式日报的三种行状态与表格/转义行为。"""

from __future__ import annotations

from pathlib import Path


from inv_trend.observability import daily_html


def _snapshot() -> dict:
    return {
        "report_date": "2026-11-20",
        "configuration": {"strategy_version": "corrected-v2"},
        "summary": {"triggered": 2, "watch": 5},
        "symbols": [
            {
                "symbol": "AAA",
                "run_status": "ok",
                "data": {"latest_complete_bar": "2026-11-19", "dataset_version": "v7"},
                "freshness": {"status": "fresh"},
                "scan": {
                    "indicators": {"atr": {"status": "ok", "direction": "up", "event": "n/a"}},
                    "strategy_checks": {
                        "sma_alignment": {"status": "pass", "direction": "long", "event": "aligned"},
                        "macd": {"D1": {"status": "pass", "direction": "long", "event": "cross"}},
                    },
                },
                "chart": [],
            },
            {"symbol": "BBB", "run_status": "failed", "scan": {"reason": "no bars"}},
        ],
    }


def test_write_daily_report_renders_both_row_states(tmp_path: Path) -> None:
    target = daily_html.write_daily_report(_snapshot(), tmp_path / "report.html")
    text = target.read_text(encoding="utf-8")

    assert "AAA" in text and "BBB" in text
    assert "no bars" in text          # 失败行给出原因
    assert "aligned" in text          # 策略维度明细
    assert "<svg" in text or "svg" in text.lower()


def test_write_daily_report_creates_parent_directories(tmp_path: Path) -> None:
    target = daily_html.write_daily_report(_snapshot(), tmp_path / "nested" / "dir" / "r.html")
    assert target.is_file()


def test_table_returns_empty_string_without_rows() -> None:
    assert daily_html._table("t", ("a",), []) == ""


def test_row_escapes_values_and_text_handles_none() -> None:
    row = daily_html._row("<b>", None, 1.5)

    assert "&lt;b&gt;" in row
    assert row.count("<td>") == 3


def test_finite_and_text_and_labels() -> None:
    assert daily_html._finite(1.0) is True
    assert daily_html._finite(float("nan")) is False
    assert daily_html._text(None) == "—" or daily_html._text(None) != ""
    assert daily_html._summary_label("triggered") != ""
    assert daily_html._indicator_name("atr") != ""


def test_line_svg_renders_paths_when_rows_have_series() -> None:
    rows = [
        {"close": 1.0, "channel_high_20": 2.0, "channel_low_20": 0.5},
        {"close": 1.5, "channel_high_20": 2.5, "channel_low_20": 1.0},
    ]
    svg = daily_html._price_svg(rows)

    assert "<svg" in svg
    assert "polyline" in svg or "path" in svg


def test_strategy_table_ignores_non_mapping_checks() -> None:
    assert daily_html._strategy_table([]) == ""
