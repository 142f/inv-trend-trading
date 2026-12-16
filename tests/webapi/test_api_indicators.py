"""指标接口合同：派生指标必须复用 data.indicators 的既有口径，缺失一律 NULL。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from inv_trend.data.indicators import trend_metrics
from inv_trend.webapi import service

FIXTURE_SNAPSHOT = Path(__file__).resolve().parents[1] / "fixtures" / "snapshot_mini"


def _fixture_bars() -> list[dict]:
    payload = json.loads((FIXTURE_SNAPSHOT / "kline" / "US" / "AAPL.json").read_text(encoding="utf-8"))
    return payload["bars"]


def test_indicators_endpoint_returns_grouped_cards(client: TestClient) -> None:
    payload = client.get("/api/indicators/US/AAPL").json()

    assert payload["market"] == "US"
    assert payload["symbol"] == "AAPL"
    assert payload["bar_count"] == len(_fixture_bars())
    titles = [group["title"] for group in payload["groups"]]
    assert titles == ["趋势结构", "动量", "波动", "区间与突破"]


def test_indicators_reuse_the_shared_indicator_math(client: TestClient) -> None:
    """接口数值必须等于直接调用 trend_metrics() 的结果，禁止另起一套算法。"""

    payload = client.get("/api/indicators/US/AAPL").json()
    expected = trend_metrics(_fixture_bars())

    cards = {item["label"]: item["value"] for group in payload["groups"] for item in group["items"]}
    assert cards["SMA20"] == service.fmt_indicator(expected["sma_20"])
    assert cards["收盘"] == service.fmt_indicator(expected["close"])
    assert payload["trend_score"] == expected["trend_score"]


def test_indicators_report_missing_samples_instead_of_zero(client: TestClient) -> None:
    """夹具只有 30 根，SMA200 应缺测：NULL 文本 + missing 说明，绝不补零。"""

    payload = client.get("/api/indicators/US/AAPL").json()
    cards = {item["label"]: item["value"] for group in payload["groups"] for item in group["items"]}

    assert payload["warmup_ok"] is False
    assert "sma_200" in payload["missing"]
    assert cards["SMA200"] == "—"
    assert cards["站上 SMA200"] == "—"
    assert cards["SMA20"] != "—", "样本足够时应正常计算 20 日均线"


def test_indicators_missing_symbol_is_503_not_fabricated(client: TestClient) -> None:
    response = client.get("/api/indicators/US/MISSING")

    assert response.status_code == 503
    assert response.json()["kind"] == "snapshot_missing"


def test_indicators_symbol_is_case_insensitive(client: TestClient) -> None:
    assert client.get("/api/indicators/us/aapl").status_code == 200


def test_indicator_groups_flag_direction_only_for_numbers() -> None:
    groups = service.indicator_groups(
        {
            "close": 100.0,
            "sma_20": 95.0,
            "momentum_20_pct": -3.5,
            "breakout_20": True,
            "above_sma_200": None,
        }
    )
    cards = {item["label"]: item for group in groups for item in group["items"]}

    assert cards["20 日动量"]["cls"] == "down"
    assert cards["20 日动量"]["value"] == "-3.50%"
    assert cards["突破 20 日高"]["cls"] == "up"
    assert cards["突破 20 日高"]["value"] == "是"
    assert cards["站上 SMA200"]["value"] == "—"
    assert cards["站上 SMA200"]["cls"] is None, "缺失不给涨跌色，避免误导"


@pytest.mark.parametrize("label", ["SMA50", "SMA200", "ATR14"])
def test_indicator_cards_keep_null_text_for_unavailable_values(label: str) -> None:
    groups = service.indicator_groups({})
    cards = {item["label"]: item["value"] for group in groups for item in group["items"]}

    assert cards[label] == "—"
