"""OKX Trafi 接入的合同测试：字段纪律、对齐规则、重试/限流、快照与渲染。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from inv_trend.data.okx_trafi import (
    OkxTrafiClient,
    classify_instrument,
    TrafiError,
    TrafiSnapshotStore,
    build_row,
    classify_swap,
    collect,
    fmt_utc8,
    ms_to_utc8,
    price_basis_for,
    session_note,
    spot_symbol_for,
)
from inv_trend.observability.静态展示 import render_snapshot_page
from inv_trend.observability.静态展示.衍生品分区 import render_derivatives_partition
from inv_trend.monitoring.K线 import render_panel


class FakeTransport:
    """按脚本回放的传输层：记录每次调用的 URL 与参数。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, params: dict):
        self.calls.append((url, dict(params)))
        if not self.script:
            return 200, {"code": "0", "data": []}
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _client(script, **kwargs):
    sleeps: list[float] = []
    clock_state = {"t": 0.0}

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock_state["t"] += seconds

    def clock() -> float:
        return clock_state["t"]

    client = OkxTrafiClient(transport=FakeTransport(script), sleep=sleep, clock=clock,
                            jitter=lambda: 0.0, **kwargs)
    return client, sleeps


def _spec(inst_id: str = "NVDA-USDT-SWAP", **over) -> dict:
    spec = {
        "instId": inst_id, "instType": "SWAP", "settleCcy": "USDT", "ctVal": "1",
        "ctValCcy": inst_id.split("-")[0], "lotSz": "0.01", "tickSz": "0.01",
        "lever": "20", "state": "live", "listTime": "1773302400000",
    }
    spec.update(over)
    return spec


def _ticker(inst_id: str = "NVDA-USDT-SWAP", **over) -> dict:
    ticker = {
        "instId": inst_id, "last": "154.24", "open24h": "160.38", "high24h": "161.0",
        "low24h": "150.0", "vol24h": "1200", "volCcy24h": "185000", "ts": "1794931200000",
    }
    ticker.update(over)
    return ticker


# --------------------------------------------------------------------------- #
# 重试 / 限流
# --------------------------------------------------------------------------- #


def test_rate_limit_code_is_retried_with_backoff():
    client, sleeps = _client([
        (200, {"code": "50011", "msg": "too many requests"}),
        (429, {"code": "50011", "msg": "too many requests"}),
        (200, {"code": "0", "data": [{"instId": "NVDA-USDT-SWAP"}]}),
    ])
    rows = client.call("/api/v5/public/instruments", {"instType": "SWAP"})
    assert rows == [{"instId": "NVDA-USDT-SWAP"}]
    assert client.calls == 3
    assert client.retries_used == 2
    assert len(sleeps) >= 2
    # 指数退避：后一次等待不短于前一次
    assert sleeps[-1] >= sleeps[-2]


def test_business_error_is_not_retried_and_raises():
    client, _ = _client([(200, {"code": "51001", "msg": "Instrument ID doesn't exist"})])
    with pytest.raises(TrafiError) as excinfo:
        client.call("/api/v5/market/index-tickers", {"instId": "NOPE"})
    assert "51001" in str(excinfo.value)
    assert client.retries_used == 0


def test_gate_spaces_calls_by_min_interval():
    client, sleeps = _client([
        (200, {"code": "0", "data": []}),
        (200, {"code": "0", "data": []}),
    ])
    client.call("/api/v5/market/tickers", {"instType": "SWAP"})
    client.call("/api/v5/market/tickers", {"instType": "SWAP"})
    assert client.waits and client.waits[0] > 0


def test_exhausted_retries_raise():
    client, _ = _client([(503, {"code": "50013"})] * 5, retries=2)
    with pytest.raises(TrafiError):
        client.call("/api/v5/market/tickers", {"instType": "SWAP"})
    assert client.calls == 3


# --------------------------------------------------------------------------- #
# 分类与美股对齐
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("base,expected,basis,spot", [
    ("NVDA", "us_equity_perp", "us_spot_adjusted_close", "NVDA"),
    ("QQQ", "us_etf_perp", "us_spot_adjusted_close", "QQQ"),
    ("US500", "us_index_perp", "trafi_contract", None),
    ("XAU", "commodity_perp", "trafi_contract", None),
    ("BTC", "crypto_perp", "okx_perp", None),
    ("SPX", "crypto_perp", "okx_perp", None),  # SPX6900 meme 币，不能当标普指数
])
def test_classification_and_price_basis(base, expected, basis, spot):
    market_type = classify_swap(base)
    assert market_type == expected
    assert price_basis_for(market_type) == basis
    assert spot_symbol_for(base) == spot


def test_equity_row_declares_spot_basis_and_contract_extras():
    row = build_row(_spec(), _ticker(),
                    funding={"fundingRate": "0.00021", "fundingTime": "1794960000000"},
                    mark={"markPx": "154.08"}, index={"idxPx": "154.08"})
    assert row["market_type"] == "us_equity_perp"
    assert row["price_basis"] == "us_spot_adjusted_close"
    assert row["price_basis_label"].startswith("现货")
    assert row["spot_symbol"] == "NVDA"
    # 合约侧信息单独字段，不冒充现货
    assert row["last"] == pytest.approx(154.24)
    assert row["funding_rate"] == pytest.approx(0.00021)
    assert row["basis_premium"] == pytest.approx((154.24 - 154.08) / 154.08 * 100, rel=1e-9)
    assert "basis_premium=(last-idxPx)/idxPx" in row["computed_fields"]
    assert row["data_source"] == "OKX Trafi"
    assert row["contract_type"]


def test_missing_fields_are_null_and_explained_never_invented():
    row = build_row(_spec("ZEC-USDT-SWAP"), None)
    assert row["last"] is None
    assert row["change_pct_24h"] is None
    assert row["updated_at_utc8"] is None
    assert "接口未返回" in row["null_fields"]["last"]
    assert "接口未返回" in row["null_fields"]["funding_rate"]
    assert row["computed_fields"] == []


def test_timestamps_are_utc8_labelled():
    # 1794873600000 ms = 2026-11-17T00:00:00Z -> 08:00 UTC+8
    assert ms_to_utc8("1794873600000") == "2026-11-17T08:00:00+08:00"
    assert fmt_utc8(datetime(2026, 11, 17, 16, 31, 11, tzinfo=timezone.utc)) == "2026-11-18T00:31:11+08:00"


def test_us_holiday_session_falls_back_to_previous_trading_day():
    saturday = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
    note = session_note("us_equity_perp", now=saturday)
    assert "休市" in note["session"]
    assert note["reference_day"] == "2026-11-20"
    crypto = session_note("crypto_perp", now=saturday)
    assert crypto["session"] == "7x24"


# --------------------------------------------------------------------------- #
# 快照：增量与归档
# --------------------------------------------------------------------------- #


def test_merge_candles_is_incremental_and_idempotent(tmp_path: Path):
    store = TrafiSnapshotStore(root=tmp_path)
    first = store.merge_candles("NVDA-USDT-SWAP", "1Dutc", [
        ["1000", "1", "2", "0.5", "1.5", "10"], ["2000", "1.5", "2.5", "1", "2", "12"],
    ])
    assert first == {"existing": 0, "added": 2, "total": 2, "path": first["path"]}
    second = store.merge_candles("NVDA-USDT-SWAP", "1Dutc", [
        ["2000", "1.5", "2.5", "1", "2", "12"], ["3000", "2", "3", "1.5", "2.5", "9"],
    ])
    assert second["existing"] == 2 and second["added"] == 1 and second["total"] == 3
    bars = store.load_candles("NVDA-USDT-SWAP", "1Dutc")
    assert [bar[0] for bar in bars] == ["1000", "2000", "3000"]


def test_snapshot_save_latest_and_prune(tmp_path: Path):
    store = TrafiSnapshotStore(root=tmp_path, keep_archives=1)
    for stamp in ("2026-11-16T00:00:00Z", "2026-11-17T00:00:00Z", "2026-11-18T00:00:00Z"):
        store.save({"generated_at_utc": stamp, "rows": []})
    assert store.latest_path.is_file()
    json.loads(store.latest_path.read_text(encoding="utf-8"))
    assert len(list((store.base_dir / "snapshots").glob("*.json"))) == 3
    removed = store.prune()
    assert len(removed) == 2
    assert len(list((store.base_dir / "snapshots").glob("*.json"))) == 1


def test_collect_records_gap_when_an_inst_type_is_unavailable():
    client, _ = _client([
        (200, {"code": "51001", "msg": "no such instType"}),
        (200, {"code": "0", "data": []}),   # coin gecko
    ])
    snapshot = collect(client, inst_types=("TRAF I",), crypto_limit=10)
    assert snapshot["inst_types"]["TRAF I"]["available"] is False
    assert any("接口未返回/未上线" in gap["reason"] for gap in snapshot["gaps"])
    assert snapshot["rows"] == []


# --------------------------------------------------------------------------- #
# 页面渲染：分区并列、现货与合约分栏
# --------------------------------------------------------------------------- #


def _snapshot_fixture() -> dict:
    equity = build_row(_spec(), _ticker(), mark={"markPx": "154.08"}, index={"idxPx": "154.08"},
                       funding={"fundingRate": "0.0002"})
    crypto = build_row(_spec("BTC-USDT-SWAP"), _ticker("BTC-USDT-SWAP", last="63767.3",
                                                       open24h="64718.2"),
                       crypto_rank=1, crypto_rank_source="coingecko")
    return {
        "generated_at_utc8": "2026-11-18T00:33:34+08:00",
        "rows": [equity, crypto],
        "counts": {"us_equity": 1, "us_etf": 0, "us_index": 0, "crypto": 1, "rows": 2},
        "gaps": [],
    }


def test_derivatives_partition_keeps_spot_and_contract_columns_apart():
    html = render_derivatives_partition(_snapshot_fixture(),
                                        spot={"NVDA": {"adjusted_close": 173.73,
                                                       "as_of": "2026-11-11"}})
    assert "加密 / 衍生品" in html
    assert "现货（美股）最新价" in html and "合约最新价" in html
    assert "OKX Trafi" in html
    # 现货列显示美股收盘，合约列显示 Trafi 合约价，两者互不串位
    assert "173.73" in html and "154.24" in html
    assert "—（无美股现货）" in html        # 加密行没有现货
    assert "OKX" in html                     # 加密标注 OKX 来源


def test_partition_states_gap_instead_of_inventing_when_snapshot_missing():
    html = render_derivatives_partition(None)
    assert "分区已就位" in html
    assert "未找到本地快照" in html


def test_snapshot_board_shows_both_partitions():
    payload = {"partial": False, "rows": [], "failed": [], "incomplete": [],
               "universe": "TEST", "price_basis": "provider_adjusted_close",
               "data_cutoff": "2026-11-17T20:00:00Z"}
    html = render_snapshot_page(payload, derivatives=_snapshot_fixture(),
                                spot={"NVDA": {"adjusted_close": 173.73, "as_of": "2026-11-11"}})
    assert '<section class="zone" id="zone-us">' in html
    assert '<section class="zone" id="zone-derivs">' in html


def test_swap_panel_refuses_to_draw_when_no_contract_exists(tmp_path: Path):
    html = render_panel(root=tmp_path, symbol="ZZZZ", frame="D1", period="D1", basis="swap")
    assert "没有对应的 OKX Trafi 合约" in html
    assert "<svg" not in html


def test_swap_panel_uses_only_trafi_candles(tmp_path: Path):
    store = TrafiSnapshotStore(root=tmp_path)
    store.save({"generated_at_utc": "2026-11-18T00:00:00Z", "rows": [
        {"inst_id": "NVDA-USDT-SWAP", "spot_symbol": "NVDA", "market_type": "us_equity_perp",
         "data_source": "OKX Trafi", "contract_type": "USDT 本位永续 · 1 张 = 1 股",
         "funding_rate": 0.0002},
    ], "gaps": []})
    bars = []
    for index in range(30):
        stamp = 1763424000000 + index * 86400000
        bars.append([str(stamp), "100", "110", "90", str(100 + index), "1000"])
    store.merge_candles("NVDA-USDT-SWAP", "1Dutc", bars)
    html = render_panel(root=tmp_path, symbol="NVDA", frame="D1", period="D1", basis="swap")
    assert "合约口径" in html and "OKX Trafi" in html
    assert "NVDA-USDT-SWAP" in html
    assert "<svg" in html
    # 现货口径仍然是另一张图，且默认不混入合约价
    spot_html = render_panel(root=tmp_path, symbol="NVDA", frame="D1", period="D1")
    assert "现货（美股）" in spot_html or "暂无可用行情" in spot_html


@pytest.mark.parametrize("inst_type,base,expected", [
    ("SWAP", "NVDA", "us_equity_perp"),
    ("FUTURES", "NVDA", "us_equity_future"),
    ("FUTURES", "US500", "us_index_future"),
    ("FUTURES", "QQQ", "us_etf_future"),
    ("SWAP", "BTC", "crypto_perp"),
    ("FUTURES", "BTC", "crypto_future"),
])
def test_classify_instrument_uses_inst_type(inst_type, base, expected):
    spec = _spec(base + "-USD_UM_XPERP-310613" if inst_type == "FUTURES" else base + "-USDT-SWAP",
                 instType=inst_type)
    assert classify_instrument(spec) == expected


def test_future_contract_label_carries_expiry_and_has_no_funding():
    spec = _spec("AAPL-USD_UM_XPERP-310613", instType="FUTURES", expTime="1939104000000",
                 alias="this_five_years", settleCcy="USD")
    row = build_row(spec, _ticker("AAPL-USD_UM_XPERP-310613", last="351.72", open24h="354.47"))
    assert row["market_type"] == "us_equity_future"
    # 有美股现货的远期合约同样走现货口径，合约价只作衍生品字段
    assert row["price_basis"] == "us_spot_adjusted_close"
    assert "到期" in row["contract_type"] and "2031" in row["contract_type"]
    assert row["expiry_utc8"].startswith("2031-06-13")
    assert row["funding_rate"] is None
    assert "远期合约无资金费" in row["funding_basis"]


def test_funding_interval_is_computed_not_assumed():
    funding = {"fundingRate": "0.0002", "fundingTime": "1794960000000",
               "nextFundingTime": "1794988800000", "premium": "0.00065"}
    row = build_row(_spec(), _ticker(), funding=funding)
    assert row["funding_interval_hours"] == pytest.approx(8.0)
    assert "8.0 小时" in row["funding_basis"]
    assert row["funding_premium"] == pytest.approx(0.00065)
    missing = build_row(_spec(), _ticker(), funding={"fundingRate": "0.0002"})
    assert missing["funding_interval_hours"] is None
    assert "结算间隔接口未返回" in missing["funding_basis"]
