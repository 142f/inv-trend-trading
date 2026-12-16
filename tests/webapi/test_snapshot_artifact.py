"""真实快照产物契约测试：直接校验 data/snapshots 下的最新快照（缺失则跳过）。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data" / "snapshots"


def latest_snapshot() -> Path:
    if not SNAPSHOTS.is_dir():
        pytest.skip("尚无 data/snapshots 产物")
    candidates = sorted(p for p in SNAPSHOTS.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if not candidates:
        pytest.skip("尚无快照目录")
    return candidates[-1]


@pytest.fixture(scope="module")
def snapshot() -> Path:
    path = latest_snapshot()
    assert (path / "meta.json").is_file(), f"快照缺少 meta.json: {path}"
    return path


def test_three_markets_present(snapshot: Path) -> None:
    meta = json.loads((snapshot / "meta.json").read_text(encoding="utf-8"))
    assert {"A", "HK", "US"} <= set(meta["markets"])
    for market, info in meta["markets"].items():
        assert info["as_of"], f"{market} 缺少 as_of"
        assert info["timezone"], f"{market} 缺少时区声明"


def test_as_of_never_in_the_future(snapshot: Path) -> None:
    meta = json.loads((snapshot / "meta.json").read_text(encoding="utf-8"))
    today = datetime.now(tz=timezone.utc).date().isoformat()
    for market, info in meta["markets"].items():
        assert info["as_of"] <= today, f"{market} as_of 在未来: {info['as_of']}"


def test_quote_rows_have_sources_and_no_fake_zeros(snapshot: Path) -> None:
    rows = json.loads((snapshot / "quotes.json").read_text(encoding="utf-8"))["rows"]
    assert rows, "快照不应为空"
    for row in rows:
        assert row["source"] in {"yahoo", "eastmoney"}, row["symbol"]
        assert row["as_of"], f"{row['market']}:{row['symbol']} 缺少 as_of"
        for field in ("open", "high", "low", "close", "prev_close", "volume"):
            value = row[field]
            assert value is None or value > 0, f"{row['symbol']}.{field}={value} 非正数值"


def test_us_missing_fields_are_declared_null_not_zero(snapshot: Path) -> None:
    meta = json.loads((snapshot / "meta.json").read_text(encoding="utf-8"))
    us_rows = [r for r in json.loads((snapshot / "quotes.json").read_text(encoding="utf-8"))["rows"] if r["market"] == "US"]
    assert us_rows, "美股行缺失"
    assert all(row["turnover"] is None for row in us_rows), "美股成交额应显式 NULL 而非 0"
    assert "turnover" in meta["markets"]["US"]["missing_fields"]


def test_every_quote_has_a_kline_file_with_matching_last_bar(snapshot: Path) -> None:
    rows = json.loads((snapshot / "quotes.json").read_text(encoding="utf-8"))["rows"] + json.loads(
        (snapshot / "indices.json").read_text(encoding="utf-8")
    )["rows"]
    missing = []
    for row in rows:
        path = snapshot / "kline" / row["market"] / f"{row['symbol']}.json"
        if not path.is_file():
            missing.append(f"{row['market']}:{row['symbol']}")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        bars = payload["bars"]
        assert bars, f"{row['symbol']} K 线为空"
        assert bars[-1]["date"] == row["as_of"], f"{row['symbol']} 末根 K 线与报价 as_of 不一致"
        dates = [bar["date"] for bar in bars]
        assert dates == sorted(dates), f"{row['symbol']} K 线未按日期升序"
    assert missing == [], f"缺少 K 线文件：{missing[:10]}"


def test_validation_report_exists_and_flags_gaps(snapshot: Path) -> None:
    validation = json.loads((snapshot / "validation.json").read_text(encoding="utf-8"))
    names = {check["name"] for check in validation["checks"]}
    assert {"缺失值统计", "异常值检查", "交易日与时区对齐"} <= names
    assert validation["nulls"], "存在源未提供字段时必须显式登记，而不是静默补零"


def test_raw_payloads_retained_for_replay(snapshot: Path) -> None:
    raw_root = SNAPSHOTS / "_raw"
    if not raw_root.is_dir():
        pytest.skip("原始响应留存目录缺失（可能是仅复用模式）")
    assert list(raw_root.rglob("*.json")), "原始响应应留存以支持复现与审计"
