"""US extras parser tests: earnings calendar and pre/post prices."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from inv_trend.data.us_extras import (
    INTRADAY_URL,
    CALENDAR_URL,
    UsExtrasClient,
    parse_earnings_calendar,
    parse_prepost,
)

EASTERN = ZoneInfo("America/New_York")


def _ts(hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 11, 19, hour, minute, tzinfo=EASTERN).timestamp())


def _payload() -> dict:
    next_day = int(datetime(2026, 11, 20, 8, 0, tzinfo=EASTERN).timestamp())
    timestamps = [_ts(8), _ts(10), _ts(17), next_day]
    return {"chart": {"result": [{
        "timestamp": timestamps,
        "indicators": {"quote": [{"close": [100.0, 110.0, 112.0, 999.0],
                                  "volume": [10, 100, 20, 5]}]},
    }]}}


def test_parse_earnings_calendar_reads_embedded_json():
    html = 'x "earningsDate":[{"raw":1801170000,"fmt":"2027-01-28"}],"isEarningsDateEstimate":true y'
    parsed = parse_earnings_calendar(html)
    assert parsed["earnings_date"] == "2027-01-28"
    assert parsed["is_estimate"] is True
    assert parsed["status"] == "ok"


def test_parse_earnings_calendar_never_invents_missing_date():
    parsed = parse_earnings_calendar("<html>no calendar</html>")
    assert parsed["status"] == "missing"
    assert parsed["earnings_date"] is None


def test_parse_prepost_splits_pre_regular_post_and_computes_changes():
    parsed = parse_prepost(_payload())
    assert parsed["status"] == "ok"
    assert parsed["date"] == "2026-11-19"
    assert parsed["premarket"]["last"] == pytest.approx(100.0)
    assert parsed["regular"]["last"] == pytest.approx(110.0)
    assert parsed["postmarket"]["last"] == pytest.approx(112.0)
    assert parsed["premarket"]["change_vs_regular_pct"] == pytest.approx((100 / 110 - 1) * 100)
    assert parsed["postmarket"]["change_vs_regular_pct"] == pytest.approx((112 / 110 - 1) * 100)


def test_parse_prepost_missing_chart():
    parsed = parse_prepost({})
    assert parsed["status"] == "missing"


class FakeExtrasTransport:
    def __init__(self):
        self.urls = []

    def __call__(self, url, headers):
        self.urls.append(url)
        if "calendar" in url:
            return 200, b'x "earningsDate":[{"raw":1801170000,"fmt":"2027-01-28"}],"isEarningsDateEstimate":true'
        return 200, json.dumps(_payload()).encode("utf-8")


def test_client_fetches_both_extras_without_network(tmp_path):
    transport = FakeExtrasTransport()
    client = UsExtrasClient(transport=transport, sleep=lambda _: None)
    payload = client.fetch_all(["AAPL"], raw_dir=tmp_path)
    assert payload["counts"] == {"requested": 1, "parsed": 1, "gaps": 0}
    assert payload["rows"]["AAPL"]["earnings"]["earnings_date"] == "2027-01-28"
    assert payload["rows"]["AAPL"]["prepost"]["regular"]["last"] == pytest.approx(110.0)
    assert (tmp_path / "AAPL.json").is_file()
    assert CALENDAR_URL.format(ticker="AAPL") in transport.urls
    assert INTRADAY_URL.format(ticker="AAPL") in transport.urls
