"""Freshness gates: no indicator may be computed on stale data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


class StaleDataError(RuntimeError):
    """Raised when a dataset is older than the configured freshness budget."""


def _parse(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        stamp = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            stamp = datetime.fromisoformat(text)
        except ValueError:
            return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def freshness_report(
    generated_at: Any,
    *,
    now: datetime | None = None,
    max_age_hours: float = 36.0,
    label: str = "",
) -> dict[str, Any]:
    """Age-based freshness; future timestamps beyond 5 minutes are clock skew."""

    if max_age_hours <= 0:
        raise ValueError("max_age_hours must be positive")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    stamp = _parse(generated_at)
    if stamp is None:
        return {
            "label": label,
            "generated_at": generated_at,
            "age_hours": None,
            "max_age_hours": float(max_age_hours),
            "fresh": False,
            "status": "missing_timestamp",
            "reason": "缺少或无法解析生成时间，禁止计算指标",
        }
    age_hours = (now.astimezone(timezone.utc) - stamp).total_seconds() / 3600.0
    future = age_hours < -5.0 / 60.0
    fresh = (not future) and age_hours <= float(max_age_hours)
    if future:
        status = "clock_skew"
        reason = "数据时间晚于本机时钟超过 5 分钟"
    elif fresh:
        status = "fresh"
        reason = f"数据年龄 {age_hours:.2f} 小时，在 {max_age_hours:g} 小时预算内"
    else:
        status = "stale"
        reason = f"数据年龄 {age_hours:.2f} 小时，超过 {max_age_hours:g} 小时预算"
    return {
        "label": label,
        "generated_at": stamp.isoformat(timespec="seconds"),
        "age_hours": age_hours,
        "max_age_hours": float(max_age_hours),
        "fresh": bool(fresh),
        "status": status,
        "reason": reason,
    }


def ensure_fresh(report: dict[str, Any]) -> dict[str, Any]:
    if not report.get("fresh"):
        raise StaleDataError(str(report.get("reason") or "data is stale"))
    return report


def bar_freshness(
    bars: list[dict[str, Any]] | list[list[Any]],
    *,
    now: datetime | None = None,
    market: str = "US",
    max_age_days: int = 4,
) -> dict[str, Any]:
    """Latest bar age in calendar days, using bar date/epoch-millisecond key."""

    if not bars:
        return {"market": market, "latest_bar": None, "age_days": None,
                "fresh": False, "reason": "无 K 线"}
    latest: datetime | None = None
    for bar in bars:
        raw = bar.get("date") if isinstance(bar, dict) else (bar[0] if bar else None)
        if raw is None:
            continue
        if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.isdigit()):
            stamp = datetime.fromtimestamp(float(raw) / 1000.0, tz=timezone.utc)
        else:
            text = str(raw)
            try:
                stamp = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        if latest is None or stamp > latest:
            latest = stamp
    now = now or datetime.now(timezone.utc)
    if latest is None:
        return {"market": market, "latest_bar": None, "age_days": None,
                "fresh": False, "reason": "K 线日期不可解析"}
    age_days = (now.astimezone(timezone.utc) - latest).total_seconds() / 86400.0
    fresh = age_days <= float(max_age_days)
    return {
        "market": market,
        "latest_bar": latest.isoformat(timespec="seconds"),
        "age_days": age_days,
        "max_age_days": int(max_age_days),
        "fresh": bool(fresh),
        "reason": "最新 K 线在允许窗口内" if fresh else f"最新 K 线距今 {age_days:.2f} 天，超过 {max_age_days} 天",
    }


def market_freshness(
    rows: list[dict[str, Any]] | None,
    *,
    now: datetime | None = None,
    market: str = "US",
    max_age_days: int = 4,
) -> dict[str, Any]:
    """Row-level freshness for a market snapshot (every row carries as_of).

    A report is fresh only when the newest bar is inside the budget *and* no row
    is older than the budget.  Stale symbols are named so a partial refresh
    cannot pass as a full one.
    """

    if max_age_days <= 0:
        raise ValueError("max_age_days must be positive")
    rows = list(rows or ())
    bars = [{"date": (row or {}).get("as_of")} for row in rows if isinstance(row, dict)]
    report = bar_freshness(bars, now=now, market=market, max_age_days=max_age_days)
    clock = now or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    stale: list[str] = []
    undated: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "")
        stamp = _parse(row.get("as_of"))
        if stamp is None:
            undated.append(symbol)
            continue
        age_days = (clock.astimezone(timezone.utc) - stamp).total_seconds() / 86400.0
        if age_days > float(max_age_days):
            stale.append(symbol)
    detail = ""
    if stale or undated:
        detail = f"{len(stale)} 行超过 {max_age_days} 天预算，{len(undated)} 行缺少 as_of"
    return {
        **report,
        "row_count": len(rows),
        "stale_count": len(stale),
        "stale_symbols": stale[:20],
        "undated_symbols": undated[:20],
        "fresh": bool(report.get("fresh")) and not stale and not undated,
        "reason": detail or report.get("reason"),
    }


def enforce_market_freshness(
    report: dict[str, Any],
    *,
    allow_stale: bool = False,
    replay: bool = False,
) -> dict[str, Any]:
    """Block a live run on stale data; replay must opt in explicitly."""

    if replay or allow_stale:
        return report
    if not report.get("fresh"):
        raise StaleDataError(str(report.get("reason") or "data is stale"))
    return report
