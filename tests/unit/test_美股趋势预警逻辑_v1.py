"""美股趋势预警：解析/清洗/信号/导出等纯逻辑合同（此前 34.6% 覆盖）。"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import pytest

from inv_trend.adapters.multi_asset import us_trend_alerts as u


def _bars(n: int = 60, *, symbol: str = "AAA") -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": symbol,
            "open": [10.0] * n,
            "high": [11.0] * n,
            "low": [9.0] * n,
            "close": [10.0] * n,
            "volume": [1000] * n,
        }
    )


def test_config_validates_top_n_and_lookback(tmp_path):
    with pytest.raises(ValueError, match="top_n"):
        u.TrendAlertConfig(top_n=0, cache_dir=tmp_path, output_dir=tmp_path)
    with pytest.raises(ValueError, match="lookback_days"):
        u.TrendAlertConfig(lookback_days=20, cache_dir=tmp_path, output_dir=tmp_path)
    config = u.TrendAlertConfig(cache_dir=str(tmp_path / "c"), output_dir=str(tmp_path / "o"),
                                local_bars_dir=str(tmp_path / "b"))
    assert isinstance(config.cache_dir, Path) and isinstance(config.output_dir, Path)
    assert isinstance(config.local_bars_dir, Path)


def test_normalize_bars_sorts_dedupes_and_drops_invalid_rows():
    df = _bars(5)
    df.loc[3, "close"] = 0.0           # 非法行被剔除
    df = pd.concat([df, df.iloc[[1]]])  # 重复日期保留最后一条
    out = u._normalize_bars(df, symbol="AAA")
    assert list(out.columns) == ["date", "symbol", "open", "high", "low", "close", "volume"]
    assert out["date"].is_monotonic_increasing
    assert len(out.drop_duplicates(subset=["date"])) == len(out)
    assert (out["close"] > 0).all()


def test_normalize_bars_resets_datetime_index_and_rejects_bad_frames():
    indexed = _bars(3).set_index("date")
    indexed.index.name = "date"
    out = u._normalize_bars(indexed.drop(columns=["symbol"]), symbol="BBB")
    assert out["symbol"].iloc[0] == "BBB"
    with pytest.raises(ValueError, match="日 K 数据为空"):
        u._normalize_bars(pd.DataFrame(), symbol="CCC")
    with pytest.raises(ValueError, match="缺少字段"):
        u._normalize_bars(pd.DataFrame({"date": ["2026-01-01"], "open": [1.0]}), symbol="DDD")


def test_detect_trend_breakouts_flags_channel_break():
    bars = _bars(60)
    bars.loc[bars.index[-1], ["high", "close"]] = [12.0, 12.0]   # 突破 20/55 日高
    alerts = u.detect_trend_breakouts(bars)
    kinds = {alert["signal_type"] for alert in alerts}
    assert u.SIGNAL_BREAK_20_HIGH in kinds
    assert u.SIGNAL_BREAK_55_HIGH in kinds
    top = next(a for a in alerts if a["signal_type"] == u.SIGNAL_BREAK_20_HIGH)
    assert top["break_pct"] > 0
    assert top["trigger_date"] == "2026-03-01"


def test_detect_trend_breakouts_flags_channel_breakdown():
    bars = _bars(60)
    bars.loc[bars.index[-1], ["low", "close"]] = [8.0, 8.0]
    kinds = {a["signal_type"] for a in u.detect_trend_breakouts(bars)}
    assert u.SIGNAL_BREAK_20_LOW in kinds and u.SIGNAL_BREAK_55_LOW in kinds


def test_detect_trend_breakouts_rejects_short_history():
    with pytest.raises(ValueError, match="至少需要 56 根 K 线"):
        u.detect_trend_breakouts(_bars(30))


def test_parse_schwab_html_rows_reads_tsraw_attributes():
    html = (
        '<table><tr><td tsraw="aapl">Apple</td><td tsraw="Apple Inc.">Apple Inc.</td>'
        '<td tsraw="7.5%">7.5%</td></tr>'
        '<tr><td tsraw="brk.b">Berkshire</td><td tsraw="Berkshire B">Berkshire B</td>'
        '<td tsraw="1,234">1,234</td></tr>'
        '<tr><td>too few cells</td></tr></table>'
    )
    rows = u._parse_schwab_html_rows(html)
    assert rows[0] == {"symbol": "AAPL", "company_name": "Apple Inc.", "weight": 7.5}
    assert rows[1] == {"symbol": "BRK-B", "company_name": "Berkshire B", "weight": 1234.0}
    assert len(rows) == 2


def test_parse_schwab_module_rows_walks_nested_nodes():
    payload = {
        "module": {
            "t": "table",
            "c": [
                {"t": "tr", "c": [
                    {"t": "td", "a": {"tsraw": "msft"}},
                    {"t": "td", "a": {"tsraw": "Microsoft"}},
                    {"t": "td", "a": {"tsraw": "5.1%"}},
                ]},
                {"t": "tr", "c": [{"t": "td", "a": {}}]},
            ],
        }
    }
    text = "var x = 1;\nthis.apiReturn = " + json.dumps(payload) + ";\n"
    rows = u._parse_schwab_module_rows(text)
    assert rows == [{"symbol": "MSFT", "company_name": "Microsoft", "weight": 5.1}]
    assert u._parse_schwab_module_rows("no payload here") == []


def test_build_monitor_pool_merges_etfs_and_keeps_weights(monkeypatch, tmp_path):
    config = u.TrendAlertConfig(etfs=("SPY", "QQQ"), top_n=2, cache_dir=tmp_path, output_dir=tmp_path)

    holdings = {
        "SPY": [
            {"symbol": "aapl", "company_name": "Apple", "weight": 7.0},
            {"symbol": "msft", "company_name": "Microsoft", "weight": 6.0},
        ],
        "QQQ": [
            {"symbol": "AAPL", "company_name": "Apple", "weight": 9.0},
            {"symbol": "", "company_name": "skip", "weight": 1.0},
        ],
    }
    monkeypatch.setattr(u, "_fetch_etf_holdings", lambda etf, cfg: holdings[etf])
    pool = u._build_monitor_pool(config)
    assert [h.symbol for h in pool] == ["AAPL", "MSFT"]
    assert pool[0].etfs == "SPY+QQQ"
    assert pool[0].weights == "SPY:7.0000%;QQQ:9.0000%"
    assert u._holding_to_row(pool[0])["etf_weights"] == pool[0].weights


def test_cache_helpers_read_write_and_expire(tmp_path):
    path = tmp_path / "cache" / "a.json"
    assert u._read_json_cache(path, 1) is None
    u._write_json(path, {"v": 1})
    assert u._read_json_cache(path, 1) == {"v": 1}
    assert u._read_json_cache(path, None) == {"v": 1}
    assert u._is_cache_fresh(path, 1) is True
    assert u._is_cache_fresh(tmp_path / "missing.json", 1) is False
    old = time.time() - 7200
    import os
    os.utime(path, (old, old))
    assert u._read_json_cache(path, 1) is None


def test_export_alerts_writes_csv_json_and_markdown(tmp_path, capsys):
    config = u.TrendAlertConfig(cache_dir=tmp_path / "c", output_dir=tmp_path / "o")
    alerts = pd.DataFrame([{**u._holding_to_row(u.Holding("AAPL", "Apple", "SPY", "SPY:7.0%")),
                            "latest_close": 12.0, "high_20": 11.0, "high_55": 11.5,
                            "low_20": 9.0, "low_55": 8.5, "signal_type": u.SIGNAL_BREAK_20_HIGH,
                            "break_pct": 3.0, "trigger_date": "2026-03-01"}], columns=u._alert_columns())
    paths = u._export_alerts(alerts, config)
    assert paths["csv"].exists() and paths["json"].exists() and paths["markdown"].exists()
    assert json.loads(paths["json"].read_text(encoding="utf-8"))[0]["symbol"] == "AAPL"
    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert markdown.startswith("| symbol | company_name |")
    assert u._to_markdown(pd.DataFrame()) == "| 结果 |\n|---|\n| 今日无触发信号 |\n"
    u._print_alerts(alerts)
    assert "发现 1 条趋势突破/跌破预警" in capsys.readouterr().out
    u._print_alerts(pd.DataFrame())
    assert "今日未发现" in capsys.readouterr().out


def test_markdown_escapes_pipes():
    assert "\\|" in u._to_markdown(pd.DataFrame([{"a": "x|y"}]))


def test_small_helpers():
    assert u._normalize_symbol(" brk.b ") == "BRK-B"
    assert u._to_float("1,234.5%") == 1234.5
    assert u._to_float("") == 0.0
    assert u._search_required(r"id=(\d+)", "x id=42", "missing") == "42"
    with pytest.raises(ValueError, match="missing"):
        u._search_required(r"id=(\d+)", "none", "missing")
    assert u._now_iso().endswith("+00:00")


def test_ensure_dirs_creates_cache_and_output(tmp_path):
    config = u.TrendAlertConfig(cache_dir=tmp_path / "c", output_dir=tmp_path / "o")
    u._ensure_dirs(config)
    assert (tmp_path / "c" / "holdings").is_dir()
    assert (tmp_path / "c" / "bars").is_dir()
    assert (tmp_path / "o").is_dir()
