"""行情快照构建：解析、校验、装配（纯函数，无网络、无旁路写盘）。

设计约束
--------
* 不编造数据：源未提供的字段一律置 None，并在 validation/meta 中注明原因。
* 口径显式：复权方式、时区、交易日对齐方式随快照一起落盘。
* 可重放：输入为原始响应 dict，函数对输入确定，便于单测与回归。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

MARKET_TZ: dict[str, str] = {
    "A": "Asia/Shanghai",
    "HK": "Asia/Hong_Kong",
    "US": "America/New_York",
}
MARKET_CLOSE: dict[str, tuple[int, int]] = {"A": (15, 0), "HK": (16, 0), "US": (16, 0)}
MARKET_CURRENCY: dict[str, str] = {"A": "CNY", "HK": "HKD", "US": "USD"}
MARKET_PRICE_DIGITS: dict[str, int] = {"A": 2, "HK": 3, "US": 2}


class SnapshotFormatError(ValueError):
    """上游响应结构不符合预期。"""


@dataclass(frozen=True)
class Bar:
    date: str
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None

    def as_dict(self) -> dict:
        return {
            "date": self.date,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


def _f(value: Any) -> float | None:
    if value is None or value == "" or value == "-":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if out != out else out


def parse_yahoo_chart(payload: dict, tz_name: str = "America/New_York") -> list[Bar]:
    """Yahoo Finance chart 响应 → 日线序列（时间戳按交易所时区落日期）。"""
    chart = (payload or {}).get("chart") or {}
    results = chart.get("result") or []
    if not results:
        raise SnapshotFormatError("Yahoo chart 无 result（可能是无效代码或限流）")
    result = results[0]
    stamps = result.get("timestamp") or []
    quotes = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    tz = ZoneInfo(result.get("meta", {}).get("exchangeTimezoneName") or tz_name)
    bars: list[Bar] = []
    for index, stamp in enumerate(stamps):
        moment = datetime.fromtimestamp(int(stamp), tz=timezone.utc).astimezone(tz)
        bars.append(
            Bar(
                date=moment.date().isoformat(),
                open=_f((quotes.get("open") or [None])[index]),
                high=_f((quotes.get("high") or [None])[index]),
                low=_f((quotes.get("low") or [None])[index]),
                close=_f((quotes.get("close") or [None])[index]),
                volume=_f((quotes.get("volume") or [None])[index]),
            )
        )
    return [bar for bar in bars if bar.close is not None]


def parse_yahoo_name(payload: dict) -> str | None:
    """Yahoo chart 的 meta 提供 shortName/longName；缺失返回 None（不猜名称）。"""
    meta = (((payload or {}).get("chart") or {}).get("result") or [{}])[0].get("meta") or {}
    return meta.get("longName") or meta.get("shortName") or None


def parse_eastmoney_kline(payload: dict) -> list[Bar]:
    """东方财富 kline 响应 → 日线序列。字段顺序见 fields2 参数。"""
    data = (payload or {}).get("data") or {}
    lines = data.get("klines") or []
    bars: list[Bar] = []
    for line in lines:
        parts = str(line).split(",")
        if len(parts) < 7:
            continue
        bars.append(
            Bar(
                date=parts[0],
                open=_f(parts[1]),
                close=_f(parts[2]),
                high=_f(parts[3]),
                low=_f(parts[4]),
                volume=_f(parts[5]),
            )
        )
    return [bar for bar in bars if bar.close is not None]


def parse_eastmoney_quote(payload: dict) -> dict:
    """东方财富快照报价 → 归一化字段（价格按 f59 小数位还原，缺失置 None）。"""
    data = (payload or {}).get("data") or {}
    digits = int(_f(data.get("f59")) or 2)
    scale = 10 ** digits

    def price(key: str) -> float | None:
        raw = _f(data.get(key))
        return None if raw is None else round(raw / scale, digits)

    stamp = _f(data.get("f86"))
    return {
        "name": data.get("f58") or None,
        "symbol": data.get("f57") or None,
        "open": price("f46"),
        "high": price("f44"),
        "low": price("f45"),
        "prev_close": price("f60"),
        "close": price("f43"),
        "change": price("f169"),
        "change_pct": None if _f(data.get("f170")) is None else round(_f(data.get("f170")) / 100, 2),
        "volume": _f(data.get("f47")),
        "turnover": _f(data.get("f48")),
        "industry": data.get("f127") or None,
        "as_of": (
            datetime.fromtimestamp(int(stamp), tz=timezone.utc).isoformat() if stamp else None
        ),
        "price_digits": digits,
    }


def session_closed(market: str, bar_date: str, now_utc: datetime) -> bool:
    """该交易日的收盘是否已结束（用于剔除盘中未完成 K 线）。"""
    tz = ZoneInfo(MARKET_TZ.get(market, "UTC"))
    local = now_utc.astimezone(tz)
    hour, minute = MARKET_CLOSE.get(market, (16, 0))
    close_at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    bar_day = date.fromisoformat(bar_date)
    if bar_day < local.date():
        return True
    if bar_day > local.date():
        return False
    return local >= close_at


def drop_incomplete_bars(market: str, bars: list[Bar], now_utc: datetime) -> tuple[list[Bar], dict | None]:
    """剔除未收盘的最后一根 K 线，并返回被剔除的说明（无剔除则为 None）。"""
    if not bars:
        return bars, None
    last = bars[-1]
    if session_closed(market, last.date, now_utc):
        return bars, None
    return bars[:-1], {
        "market": market,
        "excluded_date": last.date,
        "reason": "盘中未完成 K 线，已剔除以保证口径为最近已收盘交易日",
        "generated_at": now_utc.isoformat(),
    }


def build_quote_row(
    market: str,
    symbol: str,
    bars: list[Bar],
    *,
    name: str | None = None,
    industry: str | None = None,
    source: str | None = None,
    snapshot_quote: dict | None = None,
) -> dict:
    """用日线序列（或源快照）装配一行报价。所有缺失字段保持 None。"""
    digits = MARKET_PRICE_DIGITS.get(market, 2)
    quote = snapshot_quote or {}
    close = quote.get("close")
    prev_close = quote.get("prev_close")
    if close is None and bars:
        close = bars[-1].close
        prev_close = prev_close if prev_close is not None else (bars[-2].close if len(bars) > 1 else None)
    if prev_close is None and len(bars) > 1:
        prev_close = bars[-2].close
    change = None
    change_pct = None
    if close is not None and prev_close not in (None, 0):
        change = round(close - prev_close, digits)
        change_pct = round((close - prev_close) / prev_close * 100, 2)
    return {
        "market": market,
        "symbol": symbol,
        "name": name or quote.get("name"),
        "close": close,
        "change": change if change is not None else quote.get("change"),
        "change_pct": change_pct if change_pct is not None else quote.get("change_pct"),
        "open": quote.get("open") if quote.get("open") is not None else (bars[-1].open if bars else None),
        "high": quote.get("high") if quote.get("high") is not None else (bars[-1].high if bars else None),
        "low": quote.get("low") if quote.get("low") is not None else (bars[-1].low if bars else None),
        "prev_close": prev_close,
        "volume": quote.get("volume") if quote.get("volume") is not None else (bars[-1].volume if bars else None),
        "turnover": quote.get("turnover"),
        "currency": MARKET_CURRENCY.get(market),
        "price_digits": digits,
        "industry": industry or quote.get("industry"),
        "as_of": bars[-1].date if bars else quote.get("as_of"),
        "source": source,
    }


def validate_snapshot(
    quotes: list[dict],
    klines: dict[tuple[str, str], list[dict]],
    now_utc: datetime | None = None,
) -> dict:
    """快照体检：缺失值、异常值、时间与时区、交易日对齐，逐项给出结论。"""
    now_utc = now_utc or datetime.now(tz=timezone.utc)
    checks: list[dict] = []
    nulls: list[dict] = []

    required = ("open", "high", "low", "close", "prev_close", "volume", "turnover", "industry")
    null_counts: dict[str, int] = {}
    for field in required:
        missing = sum(1 for row in quotes if row.get(field) is None)
        null_counts[field] = missing
        if missing:
            nulls.append(
                {
                    "field": field,
                    "missing_rows": missing,
                    "reason": "数据源未提供该字段，按规范置 NULL 而非补零",
                }
            )
    checks.append(
        {
            "name": "缺失值统计",
            "status": "pass" if not nulls else "warn",
            "detail": ", ".join(f"{k}={v}" for k, v in null_counts.items()),
        }
    )

    anomalies: list[str] = []
    for row in quotes:
        high, low = row.get("high"), row.get("low")
        if high is not None and low is not None and high < low:
            anomalies.append(f"{row['market']}:{row['symbol']} high<low")
        pct = row.get("change_pct")
        if pct is not None and abs(pct) > 35:
            anomalies.append(f"{row['market']}:{row['symbol']} 涨跌幅异常 {pct}%")
        close = row.get("close")
        if close is not None and close <= 0:
            anomalies.append(f"{row['market']}:{row['symbol']} 非正价格 {close}")
    checks.append(
        {
            "name": "异常值检查",
            "status": "pass" if not anomalies else "warn",
            "detail": "; ".join(anomalies[:20]) or "未发现 high<low、非正价格或 |涨跌幅|>35% 的记录",
        }
    )

    future: list[str] = []
    unsorted: list[str] = []
    for (market, symbol), bars in klines.items():
        dates = [bar["date"] for bar in bars]
        if dates != sorted(dates):
            unsorted.append(f"{market}:{symbol}")
        tz = ZoneInfo(MARKET_TZ.get(market, "UTC"))
        today = now_utc.astimezone(tz).date().isoformat()
        if dates and dates[-1] > today:
            future.append(f"{market}:{symbol} last={dates[-1]} today={today}")
    checks.append(
        {
            "name": "交易日与时区对齐",
            "status": "pass" if not future and not unsorted else "warn",
            "detail": (
                "全部序列按交易所时区升序且不含未来日期"
                if not future and not unsorted
                else f"未来日期: {future[:5]}; 乱序: {unsorted[:5]}"
            ),
        }
    )

    by_market: dict[str, set[str]] = {}
    for row in quotes:
        by_market.setdefault(row["market"], set()).add(str(row.get("as_of")))
    aligned = all(len(values) == 1 for values in by_market.values())
    checks.append(
        {
            "name": "跨标的交易日一致性",
            "status": "pass" if aligned else "warn",
            "detail": "; ".join(f"{k}={sorted(v)}" for k, v in sorted(by_market.items())),
        }
    )

    return {
        "generated_at": now_utc.isoformat(),
        "checks": checks,
        "nulls": nulls,
        "aligned": aligned,
        "null_counts": null_counts,
    }


def expected_trading_day(market: str, as_of: str, now_utc: datetime) -> str:
    """最近已收盘交易日：as_of 之后若出现新的工作日且已收盘则前推。"""
    tz = ZoneInfo(MARKET_TZ.get(market, "UTC"))
    local = now_utc.astimezone(tz)
    hour, minute = MARKET_CLOSE.get(market, (16, 0))
    candidate = local.date()
    if local < local.replace(hour=hour, minute=minute, second=0, microsecond=0):
        candidate = candidate - timedelta(days=1)
    while candidate.weekday() >= 5:  # 周末；法定节假日由交易所原生序列兜底
        candidate = candidate - timedelta(days=1)
    return max(candidate.isoformat(), as_of) if as_of else candidate.isoformat()


def build_meta(
    *,
    quotes: list[dict],
    validation: dict,
    sources: list[dict],
    market_sources: dict[str, dict],
    excluded_bars: list[dict],
    now_utc: datetime,
    schema_version: int = 1,
) -> dict:
    markets: dict[str, dict] = {}
    for market, info in market_sources.items():
        market_rows = [row for row in quotes if row["market"] == market]
        dates = sorted({row.get("as_of") for row in market_rows if row.get("as_of")})
        as_of = dates[-1] if dates else None
        markets[market] = {
            "as_of": as_of,
            "expected_trading_day": expected_trading_day(market, as_of, now_utc) if as_of else None,
            "source": info.get("source"),
            "rows": len(market_rows),
            "timezone": MARKET_TZ.get(market),
            "calendar": "交易所原生日线序列（末根即最近已收盘交易日）",
            "missing_fields": info.get("missing_fields") or [],
            "adjust": info.get("adjust"),
        }
    return {
        "schema_version": schema_version,
        "as_of": max((m["as_of"] for m in markets.values() if m["as_of"]), default=None),
        "generated_at": now_utc.isoformat(),
        "markets": markets,
        "sources": sources,
        "universe_count": len(quotes),
        "excluded_bars": excluded_bars,
        "validation": {
            "aligned": validation.get("aligned"),
            "checks": validation.get("checks"),
            "nulls": validation.get("nulls"),
        },
        "notes": [
            "财务数据、公告、股东结构未接入：相关字段不落盘，前端显示 NULL 并注明原因。",
            "行业分类：A 股/港股取自东方财富 f127；美股 Yahoo chart 不提供，标 NULL。",
            "复权口径：A 股/港股为前复权（fqt=1），美股为 Yahoo adjclose（provider adjusted）。",
            "仅研究用途，不构成任何投资建议。",
        ],
    }
