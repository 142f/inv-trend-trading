"""Tencent quote/kline source: the A/HK fallback when Eastmoney drops us."""

from __future__ import annotations

import json
import time
from typing import Any
import urllib.error
import urllib.request

from .market_snapshot import Bar

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) inv-trend-trading/1.0"
QUOTE_URL = "https://qt.gtimg.cn/q={code}"
KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,320,qfq"


def _f(value: Any) -> float | None:
    if value is None or value == "" or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_code(market: str, symbol: str) -> str:
    """Map an exchange symbol to the Tencent code used by both endpoints."""

    text = str(symbol).strip().upper()
    if market.upper() == "HK":
        return "hk" + text.zfill(5)
    if text.startswith(("6", "9")):
        return "sh" + text
    return "sz" + text


def _fetch_text(url: str, *, retries: int = 3, timeout: float = 12.0) -> str:
    """GET with retries; bypasses a broken system proxy like the other sources."""

    last: Exception | None = None
    for attempt in range(1, retries + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("gbk", errors="replace")
        except urllib.error.URLError as exc:
            if isinstance(getattr(exc, "reason", None), FileNotFoundError):
                from urllib.request import ProxyHandler, build_opener

                with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
                    return response.read().decode("gbk", errors="replace")
            last = exc
        except OSError as exc:
            last = exc
        if attempt < retries:
            time.sleep(0.5 * 2 ** (attempt - 1))
    raise RuntimeError(f"腾讯接口失败（{retries} 次）：{url} :: {last}")


def _parse_quote(text: str) -> dict[str, Any]:
    """Parse v_sh600519="1~name~code~close~prev_close~open~..." into a row fragment."""

    if '="' not in text:
        raise ValueError("unexpected Tencent quote payload")
    body = text.split('="', 1)[1].split('";', 1)[0]
    parts = body.split("~")
    if len(parts) < 6:
        raise ValueError("Tencent quote payload has too few fields")
    return {
        "name": parts[1].strip() or None,
        "close": _f(parts[3]),
        "prev_close": _f(parts[4]),
        "open": _f(parts[5]),
    }


def _parse_kline(payload: dict[str, Any]) -> list[Bar]:
    """Parse qfqday/day rows: [date, open, close, high, low, volume, ...]."""

    data = payload.get("data") or {}
    if not isinstance(data, dict) or not data:
        raise ValueError("Tencent kline payload has no data")
    node = next(iter(data.values())) or {}
    rows = node.get("qfqday") or node.get("day") or []
    bars: list[Bar] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        date, open_, close, high, low, volume = row[:6]
        bars.append(Bar(date=str(date), open=_f(open_), high=_f(high),
                        low=_f(low), close=_f(close), volume=_f(volume)))
    if not bars:
        raise ValueError("Tencent kline payload yielded no bars")
    return bars


def fetch_bars(market: str, symbol: str) -> list[Bar]:
    payload = json.loads(_fetch_text(KLINE_URL.format(code=_to_code(market, symbol))))
    return _parse_kline(payload)


def fetch_quote(market: str, symbol: str) -> dict[str, Any]:
    return _parse_quote(_fetch_text(QUOTE_URL.format(code=_to_code(market, symbol))))
