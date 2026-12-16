"""API 集成测试 + 关键路径 E2E：全部基于本地快照夹具，无网络、可重复。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def test_healthz_reports_ok(client: TestClient) -> None:
    payload = client.get("/healthz").json()
    assert payload["status"] == "ok"


def test_meta_exposes_per_market_as_of(client: TestClient) -> None:
    payload = client.get("/api/meta").json()
    assert payload["markets"]["A"]["as_of"] == "2026-11-17"
    assert payload["markets"]["US"]["as_of"] == "2026-11-16"
    assert payload["markets"]["US"]["timezone"] == "America/New_York"


def test_quotes_returns_rows_and_indices(client: TestClient) -> None:
    payload = client.get("/api/quotes", params={"limit": 10}).json()
    symbols = {row["symbol"] for row in payload["rows"]}
    assert {"AAPL", "600519"} <= symbols
    assert payload["indices"][0]["symbol"] == "SH000001"
    assert payload["total"] == len(payload["rows"])


def test_quotes_market_filter(client: TestClient) -> None:
    payload = client.get("/api/quotes", params={"market": "a"}).json()
    assert [row["symbol"] for row in payload["rows"]] == ["600519"]


def test_quotes_symbols_filter_is_used_by_watchlist(client: TestClient) -> None:
    payload = client.get("/api/quotes", params={"symbols": "US:AAPL,A:600519"}).json()
    assert {row["symbol"] for row in payload["rows"]} == {"AAPL", "600519"}


def test_quotes_reject_out_of_range_limit(client: TestClient) -> None:
    assert client.get("/api/quotes", params={"limit": 5000}).status_code == 422


def test_quote_detail_includes_stats_and_gaps(client: TestClient) -> None:
    payload = client.get("/api/quotes/US/AAPL").json()
    assert payload["quote"]["symbol"] == "AAPL"
    labels = {item["label"]: item["value"] for item in payload["stats"]}
    assert labels["成交额"] == "—"  # 源未提供 → NULL 占位，绝不补零
    assert any("turnover" in gap for gap in payload["data_gaps"])
    assert payload["recent_closes"], "详情页应提供近端收盘序列"


def test_quote_detail_404_for_unknown_symbol(client: TestClient) -> None:
    response = client.get("/api/quotes/US/NOPE")
    assert response.status_code == 404


def test_quote_detail_symbol_is_case_insensitive(client: TestClient) -> None:
    assert client.get("/api/quotes/us/aapl").status_code == 200


def test_kline_returns_bars_and_adjustment(client: TestClient) -> None:
    payload = client.get("/api/kline/A/600519", params={"limit": 5}).json()
    assert payload["adjust"] == "前复权(fqt=1)"
    assert len(payload["bars"]) == 5
    assert payload["bars"][-1]["date"] > payload["bars"][0]["date"]


def test_kline_missing_symbol_is_503_not_fabricated(client: TestClient) -> None:
    response = client.get("/api/kline/US/MISSING")
    assert response.status_code == 503
    assert response.json()["kind"] == "snapshot_missing"


def test_search_finds_symbol_and_name(client: TestClient) -> None:
    assert client.get("/api/search", params={"q": "600519"}).json()["rows"][0]["symbol"] == "600519"
    assert client.get("/api/search", params={"q": "茅台"}).json()["rows"][0]["symbol"] == "600519"
    assert client.get("/api/search", params={"q": ""}).json()["rows"] == []


def test_csp_header_allows_only_self_scripts(client: TestClient) -> None:
    headers = client.get("/api/meta").headers
    csp = headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert headers["x-content-type-options"] == "nosniff"


def test_frontend_shell_is_served(client: TestClient) -> None:
    response = client.get("/index.html")
    assert response.status_code == 200
    assert "行情终端" in response.text


def test_missing_snapshot_yields_503(empty_snapshot_dir: Path) -> None:
    from inv_trend.webapi.app import create_app
    from inv_trend.webapi.settings import WebApiSettings

    settings = WebApiSettings(snapshot_root=empty_snapshot_dir, snapshot_name="missing")
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").json()["status"] == "degraded"
        assert client.get("/api/meta").status_code == 503


class TestCriticalPathE2E:
    """关键路径：总览 → 详情 → K 线 → 搜索 → 自选股批量取价，并交叉校验数值一致。"""

    def test_overview_to_detail_to_kline_keeps_numbers_consistent(self, client: TestClient) -> None:
        overview = client.get("/api/quotes", params={"limit": 50}).json()
        us_row = next(row for row in overview["rows"] if row["symbol"] == "AAPL")

        detail = client.get("/api/quotes/US/AAPL").json()
        assert detail["quote"]["close"] == us_row["close"]

        kline = client.get("/api/kline/US/AAPL", params={"limit": 3}).json()
        assert kline["bars"][-1]["close"] == us_row["close"]
        assert detail["recent_closes"][-1] == us_row["close"]

    def test_watchlist_round_trip(self, client: TestClient) -> None:
        first = client.get("/api/quotes", params={"symbols": "US:AAPL"}).json()["rows"]
        assert len(first) == 1
        second = client.get("/api/quotes", params={"symbols": "US:AAPL,US:AAPL"}).json()["rows"]
        assert len(second) == 1, "自选股重复代码不应放大结果"

    def test_search_then_navigate_by_market_and_symbol(self, client: TestClient) -> None:
        hit = client.get("/api/search", params={"q": "AAPL"}).json()["rows"][0]
        detail = client.get(f"/api/quotes/{hit['market']}/{hit['symbol']}").json()
        assert detail["quote"]["symbol"] == hit["symbol"]

    def test_change_pct_matches_prev_close(self, client: TestClient) -> None:
        row = client.get("/api/quotes/A/600519").json()["quote"]
        expected = round((row["close"] - row["prev_close"]) / row["prev_close"] * 100, 2)
        assert abs(row["change_pct"] - expected) <= 0.01
