"""快照装配与校验单测：交易日对齐、盘中剔除、异常值、缺口标注。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from inv_trend.data.market_snapshot import (
    Bar,
    build_meta,
    build_quote_row,
    drop_incomplete_bars,
    expected_trading_day,
    session_closed,
    validate_snapshot,
)


def bar(day: str, close: float = 100.0, open_: float | None = None) -> Bar:
    return Bar(date=day, open=close - 0.5 if open_ is None else open_, high=close + 1, low=close - 1, close=close, volume=1000)


class TestSessionClosed:
    def test_shanghai_closed_after_15(self) -> None:
        now = datetime(2026, 11, 17, 8, 0, tzinfo=timezone.utc)  # 16:00 CST
        assert session_closed("A", "2026-11-17", now) is True

    def test_shanghai_open_before_15(self) -> None:
        now = datetime(2026, 11, 17, 2, 0, tzinfo=timezone.utc)  # 10:00 CST
        assert session_closed("A", "2026-11-17", now) is False

    def test_new_york_open_at_1138_et(self) -> None:
        now = datetime(2026, 11, 17, 16, 38, tzinfo=timezone.utc)  # 11:38 EST
        assert session_closed("US", "2026-11-17", now) is False

    def test_previous_day_always_closed(self) -> None:
        now = datetime(2026, 11, 17, 16, 38, tzinfo=timezone.utc)
        assert session_closed("US", "2026-11-16", now) is True


class TestDropIncompleteBars:
    def test_drops_intraday_last_bar_with_reason(self) -> None:
        now = datetime(2026, 11, 17, 16, 38, tzinfo=timezone.utc)
        bars = [bar("2026-11-16"), bar("2026-11-17")]
        kept, dropped = drop_incomplete_bars("US", bars, now)
        assert [b.date for b in kept] == ["2026-11-16"]
        assert dropped is not None and dropped["excluded_date"] == "2026-11-17"

    def test_keeps_closed_bar(self) -> None:
        now = datetime(2026, 11, 17, 8, 30, tzinfo=timezone.utc)  # 16:30 CST
        bars = [bar("2026-11-16"), bar("2026-11-17")]
        kept, dropped = drop_incomplete_bars("A", bars, now)
        assert len(kept) == 2 and dropped is None

    def test_empty_input_is_safe(self) -> None:
        kept, dropped = drop_incomplete_bars("A", [], datetime.now(tz=timezone.utc))
        assert kept == [] and dropped is None


class TestQuoteRow:
    def test_change_derived_from_prev_close(self) -> None:
        row = build_quote_row("US", "AAPL", [bar("2026-11-13", 100.0), bar("2026-11-16", 110.0)], name="Apple", source="yahoo")
        assert row["close"] == 110.0
        assert row["prev_close"] == 100.0
        assert row["change"] == pytest.approx(10.0)
        assert row["change_pct"] == pytest.approx(10.0)
        assert row["as_of"] == "2026-11-16"

    def test_single_bar_leaves_change_null(self) -> None:
        row = build_quote_row("A", "600519", [bar("2026-11-17", 100.0)], name="贵州茅台", source="eastmoney")
        assert row["close"] == 100.0
        assert row["change"] is None and row["change_pct"] is None

    def test_source_quote_overrides_derived_values(self) -> None:
        row = build_quote_row(
            "A",
            "600519",
            [bar("2026-11-17", 100.0)],
            snapshot_quote={"close": 123.0, "prev_close": 120.0, "turnover": 999.0, "industry": "酿酒行业"},
            source="eastmoney",
        )
        assert row["close"] == 123.0
        assert row["turnover"] == 999.0
        assert row["industry"] == "酿酒行业"
        assert row["currency"] == "CNY"

    def test_missing_fields_stay_none(self) -> None:
        row = build_quote_row("US", "XYZ", [], source="yahoo")
        assert row["close"] is None
        assert row["volume"] is None
        assert row["industry"] is None


class TestValidation:
    def _quotes(self) -> list[dict]:
        return [
            {"market": "A", "symbol": "600519", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "prev_close": 1.4, "volume": 10, "turnover": 100, "industry": "酿酒", "change_pct": 1.0, "as_of": "2026-11-17"},
            {"market": "US", "symbol": "AAPL", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "prev_close": 1.4, "volume": 10, "turnover": None, "industry": None, "change_pct": 1.0, "as_of": "2026-11-16"},
        ]

    def test_null_fields_are_reported_not_silenced(self) -> None:
        result = validate_snapshot(self._quotes(), {}, datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc))
        reported = {item["field"] for item in result["nulls"]}
        assert {"turnover", "industry"} <= reported
        assert result["checks"][0]["status"] == "warn"

    def test_anomalies_flagged(self) -> None:
        bad = [{"market": "A", "symbol": "X", "open": 1, "high": 1, "low": 2, "close": 1, "prev_close": 1, "volume": 1, "turnover": 1, "industry": "x", "change_pct": 99.0, "as_of": "2026-11-17"}]
        result = validate_snapshot(bad, {}, datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc))
        detail = result["checks"][1]["detail"]
        assert "high<low" in detail and "涨跌幅异常" in detail

    def test_future_date_flagged(self) -> None:
        future = datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc)
        result = validate_snapshot([], {("A", "X"): [{"date": "2026-12-31", "close": 1.0}]}, future)
        assert result["checks"][2]["status"] == "warn"

    def test_sorted_series_passes(self) -> None:
        result = validate_snapshot([], {("A", "X"): [{"date": "2026-11-16", "close": 1.0}, {"date": "2026-11-17", "close": 2.0}]}, datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc))
        assert result["checks"][2]["status"] == "pass"


class TestExpectedTradingDay:
    def test_before_close_rolls_back_a_day(self) -> None:
        now = datetime(2026, 11, 17, 2, 0, tzinfo=timezone.utc)  # 10:00 CST 未收盘
        assert expected_trading_day("A", "2026-11-14", now) == "2026-11-16"  # 周一

    def test_after_close_uses_today(self) -> None:
        now = datetime(2026, 11, 17, 8, 0, tzinfo=timezone.utc)  # 16:00 CST
        assert expected_trading_day("A", "2026-11-17", now) == "2026-11-17"

    def test_weekend_rolls_to_friday(self) -> None:
        now = datetime(2026, 11, 15, 4, 0, tzinfo=timezone.utc)  # 周日 12:00 CST
        assert expected_trading_day("A", "2026-11-13", now) == "2026-11-13"


class TestMeta:
    def test_meta_marks_market_as_of_and_gaps(self) -> None:
        quotes = [
            {"market": "A", "symbol": "600519", "as_of": "2026-11-17"},
            {"market": "US", "symbol": "AAPL", "as_of": "2026-11-16"},
        ]
        validation = validate_snapshot([], {}, datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc))
        meta = build_meta(
            quotes=quotes,
            validation=validation,
            sources=[{"id": "eastmoney"}],
            market_sources={"A": {"source": "eastmoney", "adjust": "qfq"}, "US": {"source": "yahoo", "missing_fields": ["industry"]}},
            excluded_bars=[{"market": "US", "symbol": "AAPL", "excluded_date": "2026-11-17", "reason": "盘中"}],
            now_utc=datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc),
        )
        assert meta["markets"]["A"]["as_of"] == "2026-11-17"
        assert meta["markets"]["US"]["as_of"] == "2026-11-16"
        assert meta["markets"]["US"]["missing_fields"] == ["industry"]
        assert meta["markets"]["A"]["timezone"] == "Asia/Shanghai"
        assert meta["excluded_bars"][0]["excluded_date"] == "2026-11-17"
        assert any("不构成任何投资建议" in note for note in meta["notes"])
