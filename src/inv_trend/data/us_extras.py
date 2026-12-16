"""US equity extras: earnings calendar and pre/post-market prices.

Both adapters are read-only public Yahoo endpoints.  Parsers are pure and
covered by fixtures; network failures are recorded as gaps, never filled with
estimated values.
"""

from __future__ import annotations

import gzip
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo

__all__ = ["ExtrasTransport", "ExtrasHttpTransport"]

EASTERN = ZoneInfo("America/New_York")
CALENDAR_URL = "https://finance.yahoo.com/quote/{ticker}/calendar"
INTRADAY_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
                "?interval=5m&range=5d&includePrePost=true")
DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
EARNINGS_RE = re.compile(
    r'"earningsDate":\[\{"raw":(\d+),"fmt":"([^"]+)"\}\],"isEarningsDateEstimate":(true|false)'
)
EARNINGS_HTML_RE = re.compile(
    r'title="Earnings Date(?: \(est\.\))?"[^>]*>.*?<span class="value[^"]*" title="([^"]+)"',
    re.DOTALL,
)


class ExtrasTransport(Protocol):
    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]: ...


class ExtrasHttpTransport:
    def __init__(self, *, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        import urllib.request

        request = urllib.request.Request(url, headers=dict(headers))
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return int(response.status), raw


def parse_earnings_calendar(html: str) -> dict[str, Any]:
    """Extract next earnings date + estimate flag from a Yahoo calendar page."""

    normalized = html.replace('\\"', '"')
    match = EARNINGS_RE.search(normalized)
    if match:
        return {
            "earnings_date": match.group(2),
            "earnings_timestamp": int(match.group(1)),
            "is_estimate": match.group(3) == "true",
            "source": "Yahoo Finance quote calendar page",
            "status": "ok",
        }
    fallback = EARNINGS_HTML_RE.search(normalized)
    if fallback:
        raw_date = fallback.group(1).strip()
        try:
            normalized_date = datetime.strptime(raw_date, "%b %d, %Y").date().isoformat()
        except ValueError:
            normalized_date = raw_date
        return {
            "earnings_date": None,
            "last_earnings_date": normalized_date,
            "earnings_timestamp": None,
            "is_estimate": "est." in fallback.group(0).lower(),
            "source": "Yahoo Finance quote calendar page",
            "status": "reported",
            "reason": "仅有最近已公布日期，无未来财报日",
        }
    return {
        "earnings_date": None,
        "earnings_timestamp": None,
        "is_estimate": None,
        "source": "Yahoo Finance quote calendar page",
        "status": "missing",
        "reason": "页面未找到 earningsDate；不猜测日期",
    }


def _session_for(stamp: datetime) -> str:
    local = stamp.astimezone(EASTERN)
    minutes = local.hour * 60 + local.minute
    if 4 * 60 <= minutes < 9 * 60 + 30:
        return "premarket"
    if 9 * 60 + 30 <= minutes < 16 * 60:
        return "regular"
    if 16 * 60 <= minutes < 20 * 60:
        return "postmarket"
    return "outside"


def parse_prepost(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Latest available pre/regular/post prices from a 5-day intraday chart."""

    results = (((payload.get("chart") or {}).get("result")) or [None])[0]
    if not isinstance(results, Mapping):
        return {"status": "missing", "reason": "chart.result 缺失"}
    timestamps = results.get("timestamp") or []
    quote = (((results.get("indicators") or {}).get("quote")) or [{}])[0]
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    buckets: dict[tuple[str, str], list[tuple[datetime, float, float]]] = {}
    for index, stamp in enumerate(timestamps):
        close = closes[index] if index < len(closes) else None
        volume = volumes[index] if index < len(volumes) else None
        if close is None:
            continue
        moment = datetime.fromtimestamp(float(stamp), tz=timezone.utc)
        session = _session_for(moment)
        if session == "outside":
            continue
        key = (moment.astimezone(EASTERN).date().isoformat(), session)
        buckets.setdefault(key, []).append((moment, float(close), float(volume or 0)))
    if not buckets:
        return {"status": "missing", "reason": "无盘前/盘中/盘后 K 线"}
    regular_dates = {key[0] for key in buckets if key[1] == "regular"}
    latest_date = max(regular_dates or {key[0] for key in buckets})
    result: dict[str, Any] = {"date": latest_date, "status": "ok", "source": "Yahoo Finance chart 5m includePrePost"}
    for session in ("premarket", "regular", "postmarket"):
        rows = buckets.get((latest_date, session)) or []
        if not rows:
            result[session] = None
            continue
        rows.sort(key=lambda item: item[0])
        result[session] = {
            "last": rows[-1][1],
            "volume": sum(item[2] for item in rows),
            "bars": len(rows),
            "last_at_utc8": rows[-1][0].astimezone(timezone.utc).isoformat(timespec="seconds"),
        }
    regular = result.get("regular") or {}
    regular_close = regular.get("last")
    if regular_close:
        for session in ("premarket", "postmarket"):
            block = result.get(session)
            if block and regular_close:
                block["change_vs_regular_pct"] = (block["last"] / regular_close - 1.0) * 100.0
    return result


class UsExtrasClient:
    def __init__(self, *, transport: ExtrasTransport | None = None,
                 user_agent: str = DEFAULT_USER_AGENT,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.transport = transport or ExtrasHttpTransport()
        self.user_agent = user_agent
        self.sleep = sleep
        self.calls = 0

    @property
    def headers(self) -> dict[str, str]:
        return {"User-Agent": self.user_agent, "Accept-Encoding": "identity",
                "Accept": "text/html,application/json"}

    def _get(self, url: str) -> bytes:
        self.calls += 1
        status, body = self.transport(url, self.headers)
        if status != 200:
            raise RuntimeError(f"HTTP {status} for {url}")
        return body

    def earnings(self, ticker: str) -> dict[str, Any]:
        body = self._get(CALENDAR_URL.format(ticker=ticker))
        return parse_earnings_calendar(body.decode("utf-8", "ignore"))

    def prepost(self, ticker: str) -> dict[str, Any]:
        body = self._get(INTRADAY_URL.format(ticker=ticker))
        return parse_prepost(json.loads(body.decode("utf-8")))

    def fetch_all(self, symbols: Sequence[str], *, raw_dir: str | None = None) -> dict[str, Any]:
        from pathlib import Path

        rows: dict[str, dict[str, Any]] = {}
        gaps: list[dict[str, Any]] = []
        for symbol in symbols:
            ticker = str(symbol).strip().upper()
            row: dict[str, Any] = {"symbol": ticker}
            try:
                calendar = self.earnings(ticker)
                row["earnings"] = calendar
                if calendar.get("status") != "ok":
                    gaps.append({"symbol": ticker, "field": "earnings", "reason": calendar.get("reason")})
            except Exception as exc:
                row["earnings"] = {"status": "missing", "reason": str(exc)}
                gaps.append({"symbol": ticker, "field": "earnings", "reason": str(exc)})
            try:
                prepost = self.prepost(ticker)
                row["prepost"] = prepost
                if prepost.get("status") != "ok":
                    gaps.append({"symbol": ticker, "field": "prepost", "reason": prepost.get("reason")})
            except Exception as exc:
                row["prepost"] = {"status": "missing", "reason": str(exc)}
                gaps.append({"symbol": ticker, "field": "prepost", "reason": str(exc)})
            rows[ticker] = row
            if raw_dir:
                target = Path(raw_dir) / f"{ticker}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
            self.sleep(0.2)
        return {
            "schema": "us_extras/v1",
            "source": "Yahoo Finance calendar page + chart 5m includePrePost",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rows": rows,
            "gaps": gaps,
            "counts": {"requested": len(symbols), "parsed": len(rows), "gaps": len(gaps)},
        }
