"""美股趋势预警：取数/缓存/命令行等 IO 分支的假实现合同。"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.error import URLError

import pandas as pd
import pytest

import inv_trend.data as data_pkg
from inv_trend.adapters.multi_asset import us_trend_alerts as u


def _bars(n: int = 60, *, symbol: str = "AAA") -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "date": dates, "symbol": symbol,
            "open": [10.0] * n, "high": [11.0] * n, "low": [9.0] * n,
            "close": [10.0] * n, "volume": [1000] * n,
        }
    )


def _config(tmp_path, **kwargs) -> u.TrendAlertConfig:
    return u.TrendAlertConfig(cache_dir=tmp_path / "cache", output_dir=tmp_path / "out", **kwargs)


def test_fetch_daily_bars_prefers_registered_lake(monkeypatch, tmp_path):
    config = _config(tmp_path)
    lake = _bars(60, symbol="AAA").rename(columns={"date": "timestamp"})
    monkeypatch.setattr(data_pkg, "load_bars", lambda symbol, tf, **kw: lake)
    out = u._fetch_daily_bars("aaa", config)
    assert list(out.columns) == ["date", "symbol", "open", "high", "low", "close", "volume"]
    assert out["symbol"].iloc[0] == "AAA"


def test_fetch_daily_bars_falls_back_to_local_csv(monkeypatch, tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    _bars(60).to_csv(local / "AAA.csv", index=False)

    def missing(*args, **kwargs):
        raise FileNotFoundError("not registered")

    monkeypatch.setattr(data_pkg, "load_bars", missing)
    out = u._fetch_daily_bars("AAA", _config(tmp_path, local_bars_dir=local))
    assert len(out) == 60


def test_fetch_daily_bars_uses_fresh_cache(monkeypatch, tmp_path):
    config = _config(tmp_path)
    cache = config.cache_dir / "bars"
    cache.mkdir(parents=True)
    _bars(60).to_csv(cache / "AAA.csv", index=False)

    def missing(*args, **kwargs):
        raise KeyError("nope")

    monkeypatch.setattr(data_pkg, "load_bars", missing)
    out = u._fetch_daily_bars("AAA", config)
    assert len(out) == 60
    # 缓存命中时不得访问网络
    monkeypatch.setattr(u, "_fetch_yahoo_daily_bars", lambda *a, **k: pytest.fail("不应联网"))
    assert len(u._fetch_daily_bars("AAA", config)) == 60


def test_fetch_daily_bars_downloads_and_caches(monkeypatch, tmp_path):
    config = _config(tmp_path)
    monkeypatch.setattr(data_pkg, "load_bars", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(u, "_fetch_yahoo_daily_bars", lambda symbol, cfg: _bars(60, symbol=symbol))
    out = u._fetch_daily_bars("AAA", config)
    assert len(out) == 60
    assert (config.cache_dir / "bars" / "AAA.csv").exists()


def test_fetch_daily_bars_uses_stale_cache_when_download_fails(monkeypatch, tmp_path):
    import os
    import time

    config = _config(tmp_path)
    cache = config.cache_dir / "bars"
    cache.mkdir(parents=True)
    path = cache / "AAA.csv"
    _bars(60).to_csv(path, index=False)
    old = time.time() - 7200
    os.utime(path, (old, old))
    monkeypatch.setattr(data_pkg, "load_bars", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(u, "_fetch_yahoo_daily_bars", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert len(u._fetch_daily_bars("AAA", config)) == 60


def test_fetch_daily_bars_raises_without_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(data_pkg, "load_bars", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(u, "_fetch_yahoo_daily_bars", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        u._fetch_daily_bars("AAA", _config(tmp_path))


def test_fetch_yahoo_builds_frame_and_rejects_empty_payload(monkeypatch, tmp_path):
    payload = {"chart": {"result": [{
        "timestamp": [1767225600, 1767312000],
        "indicators": {"quote": [{"open": [1.0, 2.0], "high": [1.5, 2.5], "low": [0.5, 1.5],
                                  "close": [1.2, 2.2], "volume": [10, 20]}]},
    }]}}
    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: json.dumps(payload))
    out = u._fetch_yahoo_daily_bars("AAA", _config(tmp_path))
    assert len(out) == 2 and out["symbol"].iloc[0] == "AAA"

    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: json.dumps({"chart": {"result": []}}))
    with pytest.raises(ValueError, match="未返回行情"):
        u._fetch_yahoo_daily_bars("AAA", _config(tmp_path))


def test_http_get_text_wraps_network_errors(monkeypatch):
    def boom(request, timeout):
        raise URLError("dns")

    monkeypatch.setattr(u, "urlopen", boom)
    with pytest.raises(RuntimeError, match="请求失败"):
        u._http_get_text("https://example.invalid", timeout=1)


def test_fetch_etf_holdings_caches_then_reuses(monkeypatch, tmp_path):
    config = _config(tmp_path)
    monkeypatch.setattr(u, "_fetch_schwab_holdings", lambda etf, *, top_n, timeout: [
        {"symbol": "AAPL", "company_name": "Apple", "weight": 7.0},
    ])
    first = u._fetch_etf_holdings("spy", config)
    assert first[0]["symbol"] == "AAPL"
    assert (config.cache_dir / "holdings" / "SPY.json").exists()

    monkeypatch.setattr(u, "_fetch_schwab_holdings", lambda *a, **k: pytest.fail("应读缓存"))
    assert u._fetch_etf_holdings("SPY", config) == first


def test_fetch_etf_holdings_falls_back_to_stale_cache(monkeypatch, tmp_path):
    import os
    import time

    config = _config(tmp_path)
    path = config.cache_dir / "holdings" / "SPY.json"
    u._write_json(path, {"etf": "SPY", "holdings": [{"symbol": "MSFT", "company_name": "Microsoft", "weight": 1.0}]})
    old = time.time() - 7200
    os.utime(path, (old, old))

    def boom(*a, **k):
        raise RuntimeError("schwab down")

    monkeypatch.setattr(u, "_fetch_schwab_holdings", boom)
    assert u._fetch_etf_holdings("SPY", config)[0]["symbol"] == "MSFT"


def test_fetch_etf_holdings_raises_when_nothing_available(monkeypatch, tmp_path):
    monkeypatch.setattr(u, "_fetch_schwab_holdings", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError, match="x"):
        u._fetch_etf_holdings("SPY", _config(tmp_path))


def _module_payload(rows):
    return "this.apiReturn = " + json.dumps({"module": {"t": "table", "c": [
        {"t": "tr", "c": [
            {"t": "td", "a": {"tsraw": r[0]}}, {"t": "td", "a": {"tsraw": r[1]}},
            {"t": "td", "a": {"tsraw": r[2]}},
        ]} for r in rows
    ]}}) + ";\n"


def test_fetch_schwab_holdings_pages_until_top_n(monkeypatch):
    index_html = "var gSymbolWSODIssue = 'WSOD1';"
    pages = {1: _module_payload([("AAPL", "Apple", "5%" )]), 2: _module_payload([("MSFT", "Microsoft", "4%")])}
    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: index_html)
    monkeypatch.setattr(u, "_fetch_schwab_holdings_page",
                        lambda etf, wsod, *, page, num_rows, timeout: pages.get(page, ""))
    holdings = u._fetch_schwab_holdings("SPY", top_n=2, timeout=1)
    assert [h["symbol"] for h in holdings] == ["AAPL", "MSFT"]


def test_fetch_schwab_holdings_falls_back_to_html_rows(monkeypatch):
    index_html = (
        "var gSymbolWSODIssue = 'WSOD1';"
        '<tr><td tsraw="aapl">x</td><td tsraw="Apple">Apple</td><td tsraw="5%">5%</td></tr>'
    )
    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: index_html)
    monkeypatch.setattr(u, "_fetch_schwab_holdings_page", lambda *a, **k: "no payload")
    holdings = u._fetch_schwab_holdings("SPY", top_n=1, timeout=1)
    assert holdings == [{"symbol": "AAPL", "company_name": "Apple", "weight": 5.0}]


def test_fetch_schwab_holdings_reports_missing_wsod_and_empty_result(monkeypatch):
    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: "no wsod here")
    with pytest.raises(ValueError, match="wsodissue"):
        u._fetch_schwab_holdings("SPY", top_n=1, timeout=1)

    monkeypatch.setattr(u, "_http_get_text", lambda url, timeout: "var gSymbolWSODIssue = 'W';")
    monkeypatch.setattr(u, "_fetch_schwab_holdings_page", lambda *a, **k: "")
    with pytest.raises(ValueError, match="未获取到持仓数据"):
        u._fetch_schwab_holdings("SPY", top_n=1, timeout=1)


def test_run_us_trend_alerts_tolerates_single_symbol_failure(monkeypatch, tmp_path):
    config = _config(tmp_path, request_sleep_seconds=0.0)
    monkeypatch.setattr(u, "_build_monitor_pool", lambda cfg: [
        u.Holding("AAA", "Alpha", "SPY", "SPY:1.0%"),
        u.Holding("BBB", "Beta", "QQQ", "QQQ:2.0%"),
    ])
    broken = _bars(60)
    broken.loc[broken.index[-1], ["high", "close"]] = [12.0, 12.0]

    def fake_bars(symbol, cfg):
        if symbol == "BBB":
            raise RuntimeError("下载失败")
        return broken

    monkeypatch.setattr(u, "_fetch_daily_bars", fake_bars)
    result = u.run_us_trend_alerts(config)
    assert list(result.columns) == u._alert_columns()
    assert set(result["symbol"]) == {"AAA"}
    stamp = pd.Timestamp.now().strftime("%Y%m%d")
    assert (config.output_dir / f"us_trend_alerts_{stamp}.csv").exists()
    assert (config.output_dir / f"us_trend_alerts_{stamp}.md").exists()


def test_main_maps_cli_arguments_to_config(monkeypatch, tmp_path):
    captured = {}

    def fake_run(config):
        captured["config"] = config
        return pd.DataFrame(columns=u._alert_columns())

    monkeypatch.setattr(u, "run_us_trend_alerts", fake_run)
    u.main(["--etfs", "spy", "qqq", "--top-n", "5", "--lookback-days", "120",
            "--cache-dir", str(tmp_path / "c"), "--output-dir", str(tmp_path / "o"),
            "--local-bars-dir", str(tmp_path / "b"), "--force-refresh"])
    config = captured["config"]
    assert config.etfs == ("SPY", "QQQ")
    assert config.top_n == 5 and config.lookback_days == 120
    assert config.force_refresh is True
    assert isinstance(config.local_bars_dir, Path)


def test_build_arg_parser_defaults():
    args = u.build_arg_parser().parse_args([])
    assert args.top_n == u.DEFAULT_TOP_N
    assert tuple(args.etfs) == tuple(u.DEFAULT_ETFS)
    assert args.force_refresh is False and args.verbose is False
