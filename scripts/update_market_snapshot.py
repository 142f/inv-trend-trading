"""行情快照更新脚本：A 股 / 港股 / 美股按各市场最近已收盘交易日对齐。

特性
----
* 可复现：同样的上游响应 + 同样的参数 → 同样的快照（纯函数装配在 inv_trend.data.market_snapshot）。
* 可增量：原始响应留存于 data/snapshots/_raw/<run>/<market>/，若已有响应覆盖目标交易日则直接复用。
* 可重试：单标的请求失败按指数退避重试；仍失败则记录失败清单并以 NULL 落盘，绝不填充假数据。

用法::

    python scripts/update_market_snapshot.py
    python scripts/update_market_snapshot.py --markets US
    python scripts/update_market_snapshot.py --force
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from inv_trend.data import tencent_snapshot as tencent
from inv_trend.data.market_snapshot import (
    Bar,
    build_meta,
    build_quote_row,
    drop_incomplete_bars,
    parse_eastmoney_kline,
    parse_eastmoney_quote,
    parse_yahoo_chart,
    parse_yahoo_name,
    validate_snapshot,
)

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) inv-trend-trading/1.0"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d"
EM_KLINE = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}"
    "&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57&klt=101&fqt=1&end=20500101&lmt=320"
)
EM_QUOTE = (
    "https://push2.eastmoney.com/api/qt/stock/get?secid={secid}"
    "&fields=f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f86,f127,f169,f170"
)

SOURCES = [
    {
        "id": "yahoo",
        "name": "Yahoo Finance Chart API",
        "url": "https://query1.finance.yahoo.com/v8/finance/chart/",
        "license": "公开接口，仅供研究用途；字段与口径以官方为准",
        "fields": ["open", "high", "low", "close", "volume", "adjclose"],
    },
    {
        "id": "eastmoney",
        "name": "东方财富公开行情接口（push2 / push2his）",
        "url": "https://push2his.eastmoney.com/api/qt/stock/kline/get",
        "license": "公开披露行情，仅供研究用途",
        "fields": ["open", "high", "low", "close", "volume", "turnover", "amount", "industry"],
    },
]


def fetch_json(url: str, *, retries: int = 3, timeout: float = 15.0) -> tuple[dict, dict]:
    """带指数退避重试的 GET。返回 (payload, meta)。"""
    last_error: Exception | None = None
    started = time.monotonic()
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    raw = response.read()
            except urllib.error.URLError as exc:
                # 本机系统代理坏掉时 urlopen 在发请求前就抛 FileNotFoundError；
                # 直连重试一次，避免把代理问题误判成数据源不可用。
                if not isinstance(getattr(exc, "reason", None), FileNotFoundError):
                    raise
                from urllib.request import ProxyHandler, build_opener

                with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
                    raw = response.read()
            return json.loads(raw), {
                "url": url,
                "attempt": attempt,
                "bytes": len(raw),
                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            }
        except (OSError, TimeoutError, json.JSONDecodeError) as error:  # URLError/RemoteDisconnected 均为 OSError
            last_error = error
            if attempt < retries:
                time.sleep(0.4 * 2 ** (attempt - 1))
    raise RuntimeError(f"请求失败（{retries} 次重试后）：{url} :: {last_error}")


def load_universe(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    members = payload.get("members") if isinstance(payload, dict) else payload
    out: list[dict] = []
    for item in members or []:
        if isinstance(item, str):
            out.append({"symbol": item})
        elif isinstance(item, dict) and (item.get("symbol") or item.get("code")):
            out.append(item)
    return out


def us_symbols(path: Path) -> list[str]:
    """QQQ/SPY 权重名单：递归收集 symbol 字段并去重。"""
    payload = json.loads(path.read_text(encoding="utf-8"))
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            token = node.get("symbol") or node.get("code") or node.get("ticker")
            if isinstance(token, str) and token.isalpha() and len(token) <= 6:
                found.add(token.upper())
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return sorted(found)


def raw_path(raw_dir: Path, market: str, symbol: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in symbol)
    return raw_dir / market / f"{safe}.json"


def read_raw(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return payload.get("payload") if isinstance(payload, dict) and "payload" in payload else payload


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def update_us(
    symbols: list[str], raw_dir: Path, force: bool, log: list[str], names: dict[str, str] | None = None
) -> dict[str, list[Bar]]:
    out: dict[str, list[Bar]] = {}
    names = names if names is not None else {}
    for symbol in symbols:
        path = raw_path(raw_dir, "US", symbol)
        payload = None if force else read_raw(path)
        if payload is not None:
            log.append(f"US {symbol}: 复用原始响应")
        else:
            try:
                payload, meta = fetch_json(YAHOO_CHART.format(symbol=urllib.parse.quote(symbol)))
                write_json(path, {"payload": payload, "meta": meta})
                log.append(f"US {symbol}: 抓取成功 {meta['elapsed_ms']}ms")
            except RuntimeError as error:
                log.append(f"US {symbol}: 抓取失败 {error}")
                continue
        try:
            out[symbol] = parse_yahoo_chart(payload)
            name = parse_yahoo_name(payload)
            if name:
                names[symbol] = name
        except Exception as error:  # 单标的解析失败不阻断整批
            log.append(f"US {symbol}: 解析失败 {error}")
    return out


def update_em(market: str, members: list[dict], raw_dir: Path, force: bool, log: list[str]) -> tuple:
    klines: dict[str, list[Bar]] = {}
    quotes: dict[str, dict] = {}
    sources: dict[str, str] = {}
    for member in members:
        symbol, secid = str(member["symbol"]), str(member["secid"])
        kpath = raw_path(raw_dir, market, symbol + "_kline")
        qpath = raw_path(raw_dir, market, symbol + "_quote")
        kpayload = None if force else read_raw(kpath)
        qpayload = None if force else read_raw(qpath)
        if kpayload is None:
            try:
                # 东财对 A/HK 连续断连时不要用满重试预算，失败立刻切腾讯备用源
                kpayload, meta = fetch_json(EM_KLINE.format(secid=secid), retries=1, timeout=5.0)
                write_json(kpath, {"payload": kpayload, "meta": meta})
            except RuntimeError as error:
                log.append(f"{market} {symbol}: K 线失败 {error}")
                if market in {"A", "HK"}:
                    try:
                        klines[symbol] = tencent.fetch_bars(market, symbol)
                        quotes[symbol] = tencent.fetch_quote(market, symbol)
                        sources[symbol] = "tencent"
                        log.append(f"{market} {symbol}: 东财失败，已用腾讯备用源")
                    except (RuntimeError, ValueError, OSError) as fallback_error:
                        log.append(f"{market} {symbol}: 腾讯备用源也失败 {fallback_error}")
                continue
        if qpayload is None:
            try:
                qpayload, meta = fetch_json(EM_QUOTE.format(secid=secid), retries=1, timeout=5.0)
                write_json(qpath, {"payload": qpayload, "meta": meta})
            except RuntimeError as error:
                log.append(f"{market} {symbol}: 报价失败 {error}")
        try:
            klines[symbol] = parse_eastmoney_kline(kpayload)
        except Exception as error:
            log.append(f"{market} {symbol}: K 线解析失败 {error}")
            continue
        quotes[symbol] = parse_eastmoney_quote(qpayload or {})
        sources[symbol] = "eastmoney"
    return klines, quotes, sources


def update_em_batch(members: list[dict], raw_dir: Path, force: bool, log: list[str]) -> tuple:
    by_market: dict[str, list[dict]] = {}
    for member in members:
        by_market.setdefault(str(member.get("market", "A")).upper(), []).append(member)
    all_klines: dict[tuple[str, str], list[Bar]] = {}
    all_quotes: dict[tuple[str, str], dict] = {}
    all_sources: dict[tuple[str, str], str] = {}
    for market, group in by_market.items():
        klines, quotes, sources = update_em(market, group, raw_dir, force, log)
        for symbol, bars in klines.items():
            all_klines[(market, symbol)] = bars
        for symbol, quote in quotes.items():
            all_quotes[(market, symbol)] = quote
        for symbol, source in sources.items():
            all_sources[(market, symbol)] = source
    return all_klines, all_quotes, all_sources


def fetch_indices(indices_cfg: list[dict], markets: list[str], raw_dir: Path, force: bool, log: list[str]) -> dict:
    out: dict[tuple[str, str], list[Bar]] = {}
    for index in indices_cfg:
        market = str(index.get("market", "")).upper()
        if market not in markets:
            continue
        symbol = str(index["symbol"])
        source_symbol = str(index.get("source_symbol") or symbol)
        secid = index.get("secid")
        if secid:
            path = raw_path(raw_dir, market, symbol + "_kline")
            payload = None if force else read_raw(path)
            if payload is None:
                try:
                    payload, meta = fetch_json(EM_KLINE.format(secid=secid))
                    write_json(path, {"payload": payload, "meta": meta})
                except RuntimeError as error:
                    log.append(f"{market} {symbol}: 指数抓取失败 {error}")
                    continue
            out[(market, symbol)] = parse_eastmoney_kline(payload)
        else:
            path = raw_path(raw_dir, market, source_symbol)
            payload = None if force else read_raw(path)
            if payload is None:
                try:
                    payload, meta = fetch_json(YAHOO_CHART.format(symbol=urllib.parse.quote(source_symbol)))
                    write_json(path, {"payload": payload, "meta": meta})
                except RuntimeError as error:
                    log.append(f"{market} {symbol}: 指数抓取失败 {error}")
                    continue
            out[(market, symbol)] = parse_yahoo_chart(payload)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="更新 A 股/港股/美股行情快照")
    parser.add_argument("--markets", default="US,A,HK", help="逗号分隔，如 US,A,HK")
    parser.add_argument("--force", action="store_true", help="忽略原始响应缓存，强制重新抓取")
    parser.add_argument("--snapshot-id", default=None, help="快照目录名，默认取生成日（Asia/Shanghai）")
    parser.add_argument("--out-root", default=str(REPO_ROOT / "data" / "snapshots"))
    parser.add_argument(
        "--us-universe",
        default=str(REPO_ROOT / "config" / "universes" / "qqq_spy_top100_20261023.json"),
    )
    parser.add_argument(
        "--core-universe",
        default=str(REPO_ROOT / "config" / "universes" / "核心标的_A股港股_v1.json"),
    )
    args = parser.parse_args(argv)

    markets = [m.strip().upper() for m in args.markets.split(",") if m.strip()]
    now_utc = datetime.now(tz=timezone.utc)
    raw_dir = Path(args.out_root) / "_raw" / now_utc.strftime("%Y-%m-%d")
    log: list[str] = []

    core = load_universe(Path(args.core_universe))
    core_payload = json.loads(Path(args.core_universe).read_text(encoding="utf-8"))
    indices_cfg = list(core_payload.get("indices") or []) + list(core_payload.get("us_indices") or [])

    bars_by_key: dict[tuple[str, str], list[Bar]] = {}
    source_quotes: dict[tuple[str, str], dict] = {}

    us_names: dict[str, str] = {}
    if "US" in markets:
        symbols = us_symbols(Path(args.us_universe))
        log.append(f"US 名单 {len(symbols)} 个标的")
        for symbol, bars in update_us(symbols, raw_dir, args.force, log, us_names).items():
            bars_by_key[("US", symbol)] = bars

    em_members = [m for m in core if str(m.get("market", "")).upper() in markets]
    all_klines, all_quotes, row_sources = update_em_batch(em_members, raw_dir, args.force, log)
    bars_by_key.update(all_klines)
    source_quotes.update(all_quotes)
    if "US" in markets:
        for index in core_payload.get("us_indices") or []:
            source_symbol = str(index.get("source_symbol") or index["symbol"])
            path = raw_path(raw_dir, "US", source_symbol)
            payload = None if args.force else read_raw(path)
            if payload is None:
                try:
                    payload, meta = fetch_json(YAHOO_CHART.format(symbol=urllib.parse.quote(source_symbol)))
                    write_json(path, {"payload": payload, "meta": meta})
                except RuntimeError as error:
                    log.append(f"US {index['symbol']}: 指数抓取失败 {error}")
                    continue
            us_names[str(index["symbol"])] = str(index.get("name") or "")
    bars_by_key.update(fetch_indices(indices_cfg, markets, raw_dir, args.force, log))

    cleaned: dict[tuple[str, str], list[Bar]] = {}
    excluded: list[dict] = []
    for key, bars in bars_by_key.items():
        kept, dropped = drop_incomplete_bars(key[0], bars, now_utc)
        cleaned[key] = kept
        if dropped:
            excluded.append({**dropped, "symbol": key[1]})
    bars_by_key = cleaned

    names = {**us_names, **{str(i["symbol"]): i.get("name") for i in indices_cfg}}
    quotes: list[dict] = []
    for (market, symbol), bars in bars_by_key.items():
        quotes.append(
            build_quote_row(
                market,
                symbol,
                bars,
                name=names.get(symbol),
                source="yahoo" if market == "US" else row_sources.get((market, symbol), "eastmoney"),
                snapshot_quote=source_quotes.get((market, symbol)),
            )
        )
    quotes.sort(key=lambda row: (row["market"], row["symbol"]))

    market_sources = {
        "A": {"source": "eastmoney", "adjust": "前复权(fqt=1)", "missing_fields": []},
        "HK": {"source": "eastmoney", "adjust": "前复权(fqt=1)", "missing_fields": []},
        "US": {
            "source": "yahoo",
            "adjust": "provider adjusted close",
            "missing_fields": ["industry", "turnover", "market_cap"],
        },
    }
    validation = validate_snapshot(
        quotes,
        {(m, s): [b.as_dict() for b in bars] for (m, s), bars in bars_by_key.items()},
        now_utc,
    )
    meta = build_meta(
        quotes=quotes,
        validation=validation,
        sources=SOURCES,
        market_sources={k: v for k, v in market_sources.items() if k in markets},
        excluded_bars=excluded,
        now_utc=now_utc,
    )

    index_symbols = {str(i["symbol"]) for i in indices_cfg}
    index_rows = [row for row in quotes if row["symbol"] in index_symbols]
    constituents = [row for row in quotes if row["symbol"] not in index_symbols]

    # 一次运行 = 一个快照目录（按生成日命名），各市场 as_of 在 meta 内分别标注
    snapshot_id = args.snapshot_id or now_utc.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
    out_dir = Path(args.out_root) / snapshot_id
    write_json(out_dir / "meta.json", meta)
    write_json(out_dir / "validation.json", validation)
    write_json(out_dir / "quotes.json", {"as_of": meta["as_of"], "rows": constituents})
    write_json(out_dir / "indices.json", {"as_of": meta["as_of"], "rows": index_rows})
    for (market, symbol), bars in bars_by_key.items():
        write_json(
            out_dir / "kline" / market / (symbol + ".json"),
            {
                "market": market,
                "symbol": symbol,
                "adjust": market_sources.get(market, {}).get("adjust"),
                "source": "yahoo" if market == "US" else row_sources.get((market, symbol), "eastmoney"),
                "as_of": bars[-1].date if bars else None,
                "bars": [b.as_dict() for b in bars],
            },
        )

    failures = [line for line in log if "失败" in line]
    write_json(
        out_dir / "run_log.json",
        {"generated_at": now_utc.isoformat(), "markets": markets, "failures": failures, "log": log},
    )
    print(
        json.dumps(
            {
                "snapshot_dir": str(out_dir),
                "markets": {k: v["as_of"] for k, v in meta["markets"].items()},
                "quotes": len(constituents),
                "indices": len(index_rows),
                "bars_total": sum(len(v) for v in bars_by_key.values()),
                "excluded_intraday_bars": len({(e["market"], e["symbol"]) for e in excluded}),
                "failures": failures[:10],
                "validation": [c["status"] + " " + c["name"] for c in validation["checks"]],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
