"""Routing rules between the US equity primary source and OKX TradFi.

TradFi (X-Perps) is a price-exposure venue, never a share register: no dividends,
no voting rights, 7x24 trading, USDT/USD settlement.  When a symbol is covered by
the real US equity source, the US source owns the truth (OHLCV, adjusted close,
dividends, earnings, pre/post session data); TradFi is only a non-session price
reference.  Symbols without US coverage (indices, uncovered names, crypto) may
use TradFi as their primary price series.

This module is pure: callers pass rows and clocks, nothing here performs IO.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

US_EQUITY_TYPES = frozenset({"us_equity_perp", "us_equity_future"})
US_ETF_TYPES = frozenset({"us_etf_perp", "us_etf_future"})
US_INDEX_TYPES = frozenset({"us_index_perp", "us_index_future"})
US_SPOT_TYPES = US_EQUITY_TYPES | US_ETF_TYPES
TRADFI_EQUITY_TYPES = US_SPOT_TYPES | US_INDEX_TYPES
COMMODITY_TYPES = frozenset({"commodity_perp", "commodity_future"})
CRYPTO_TYPES = frozenset({"crypto_perp", "crypto_future"})

US_EASTERN = ZoneInfo("America/New_York")
US_REGULAR_OPEN = time(9, 30)
US_REGULAR_CLOSE = time(16, 0)

# OKX TradFi is not offered to US persons and is unavailable in restricted
# jurisdictions.  "restricted" is a deliberate generic bucket: onboarding must
# resolve the actual country list before enabling live use.
BLOCKED_REGIONS = frozenset({
    "US", "USA", "UNITED STATES", "UNITED_STATES", "UNITED STATES OF AMERICA",
    "RESTRICTED", "SANCTIONED",
})

TRADFI_PRICE_CHARACTERISTICS: dict[str, Any] = {
    "settlement": "USDT/USD",
    "hours": "7x24",
    "dividends": False,
    "voting_rights": False,
    "price_band_pct": 10.0,
    "us_session_quote": "Pyth/Ondo 等报价为主",
    "off_session_quote": "合约价，受 ±10% 价格带约束",
    "is_real_share": False,
}


def _normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def _market_type(row: Mapping[str, Any]) -> str:
    return str(row.get("market_type") or "").strip().lower()


def us_session_state(now: datetime | None = None) -> dict[str, Any]:
    """Regular US cash session state in America/New_York (holidays not modelled)."""

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    eastern = now.astimezone(US_EASTERN)
    weekday_open = eastern.weekday() < 5
    in_hours = US_REGULAR_OPEN <= eastern.time() < US_REGULAR_CLOSE
    is_open = bool(weekday_open and in_hours)
    return {
        "is_open": is_open,
        "session": "regular" if is_open else "closed",
        "timezone": "America/New_York",
        "local_time": eastern.isoformat(timespec="seconds"),
        "rule": "周一至周五 09:30-16:00 ET；法定节假日需由交易所日历覆盖",
        "holiday_calendar_applied": False,
    }


def tradfi_availability(region: str) -> dict[str, Any]:
    """Availability/degradation decision for the caller's region."""

    normalized = _normalize_symbol(region).replace("-", " ")
    blocked = normalized in BLOCKED_REGIONS or "UNITED STATES" in normalized
    return {
        "region": region,
        "available": not blocked,
        "reason": (
            "OKX TradFi 对美国及受限地区不可用"
            if blocked
            else "该地区未命中本地阻断名单；上线前仍需按 OKX 条款逐地区核验"
        ),
        "verification_required": not blocked,
        "degradation": (
            "TradFi 行降级为无数据；美股主源行不受影响"
            if blocked
            else "无需降级"
        ),
    }


def route_row(
    row: Mapping[str, Any],
    us_symbols: Iterable[str],
    *,
    tradfi_available: bool = True,
) -> dict[str, Any]:
    """Return the source decision for one TradFi row."""

    covered = {_normalize_symbol(item) for item in us_symbols}
    market_type = _market_type(row)
    spot_symbol = _normalize_symbol(row.get("spot_symbol"))
    code = _normalize_symbol(row.get("code") or row.get("symbol"))
    symbol = spot_symbol or code
    inst_id = str(row.get("inst_id") or "")

    base: dict[str, Any] = {
        "symbol": symbol,
        "inst_id": inst_id,
        "market_type": market_type,
        "tradfi_price_characteristics": dict(TRADFI_PRICE_CHARACTERISTICS),
    }

    if market_type in US_SPOT_TYPES:
        if symbol and symbol in covered:
            base.update({
                "route": "us_primary",
                "decision": "美股主源 + TradFi叠加",
                "primary_source": "yahoo_chart",
                "secondary_source": "okx_tradfi",
                "tradfi_usage": "non_us_session_reference",
                "reason": (
                    "标的在美股主源覆盖清单内：OHLCV/复权/股息/财报/盘前盘后以美股为准；"
                    "TradFi 仅在美股非交易时段作价格与敞口参考"
                ),
                "degraded": False,
            })
        else:
            base.update({
                "route": "tradfi_only",
                "decision": "仅TradFi",
                "primary_source": "okx_tradfi",
                "secondary_source": None,
                "tradfi_usage": "primary_price",
                "reason": (
                    "美股主源未覆盖该标的：仅用 TradFi 价格，不含股息/投票权；"
                    "不得当作真实持股"
                ),
                "degraded": False,
            })
    elif market_type in US_INDEX_TYPES:
        base.update({
            "route": "tradfi_only",
            "decision": "仅TradFi",
            "primary_source": "okx_tradfi",
            "secondary_source": None,
            "tradfi_usage": "price_reference",
            "reason": "指数无可成交现货个股；使用 TradFi 指数合约价，仅作方向参考",
            "degraded": False,
        })
    elif market_type in COMMODITY_TYPES:
        base.update({
            "route": "tradfi_only",
            "decision": "仅TradFi",
            "primary_source": "okx_tradfi",
            "secondary_source": None,
            "tradfi_usage": "price_reference",
            "reason": "商品价格敞口：仅追踪合约价，不含现货、股息与投票权",
            "degraded": False,
        })
    elif market_type in CRYPTO_TYPES:
        base.update({
            "route": "crypto_top",
            "decision": "加密Top20",
            "primary_source": "okx",
            "secondary_source": None,
            "tradfi_usage": "crypto_perp_price",
            "reason": "加密市值榜标的：OKX USDT 永续为主价格序列",
            "degraded": False,
        })
    else:
        base.update({
            "route": "unclassified",
            "decision": "未归类",
            "primary_source": None,
            "secondary_source": None,
            "tradfi_usage": "none",
            "reason": "market_type 未识别，不猜测数据源",
            "degraded": True,
        })

    if not tradfi_available and base["route"] != "us_primary":
        base["degraded"] = True
        base["primary_source"] = None
        base["reason"] = base["reason"] + "；TradFi 在本地域不可用，降级为无数据"
    return base


def build_overlap_table(
    rows: Sequence[Mapping[str, Any]],
    us_symbols: Iterable[str],
    *,
    tradfi_available: bool = True,
) -> dict[str, Any]:
    """One row per underlying symbol, with per-contract detail preserved."""

    covered = {_normalize_symbol(item) for item in us_symbols}
    grouped: dict[str, dict[str, Any]] = {}
    for raw in rows:
        decision = route_row(raw, covered, tradfi_available=tradfi_available)
        symbol = decision["symbol"]
        if not symbol:
            continue
        key = symbol
        item = grouped.get(key)
        if item is None:
            item = {
                "symbol": symbol,
                "decision": decision["decision"],
                "route": decision["route"],
                "primary_source": decision["primary_source"],
                "secondary_source": decision["secondary_source"],
                "tradfi_usage": decision["tradfi_usage"],
                "reason": decision["reason"],
                "degraded": decision["degraded"],
                "market_types": [],
                "inst_ids": [],
            }
            grouped[key] = item
        if decision["market_type"] and decision["market_type"] not in item["market_types"]:
            item["market_types"].append(decision["market_type"])
        if decision["inst_id"] and decision["inst_id"] not in item["inst_ids"]:
            item["inst_ids"].append(decision["inst_id"])
        # A symbol covered by the US source must never be downgraded by a
        # secondary contract row (e.g. perp + future of the same underlying).
        if decision["route"] == "us_primary":
            item.update({
                "decision": decision["decision"], "route": decision["route"],
                "primary_source": decision["primary_source"],
                "secondary_source": decision["secondary_source"],
                "tradfi_usage": decision["tradfi_usage"], "reason": decision["reason"],
                "degraded": False,
            })

    order = {"us_primary": 0, "tradfi_only": 1, "crypto_top": 2, "unclassified": 3}
    table = sorted(grouped.values(), key=lambda item: (order.get(item["route"], 9), item["symbol"]))
    counts = {
        "us_primary": sum(1 for item in table if item["route"] == "us_primary"),
        "tradfi_only": sum(1 for item in table if item["route"] == "tradfi_only"),
        "crypto_top": sum(1 for item in table if item["route"] == "crypto_top"),
        "unclassified": sum(1 for item in table if item["route"] == "unclassified"),
        "symbols": len(table),
    }
    return {
        "us_coverage": len(covered),
        "tradfi_available": bool(tradfi_available),
        "counts": counts,
        "rows": table,
    }


def price_band_check(
    contract_price: float | None,
    reference_price: float | None,
    *,
    band_pct: float = 10.0,
) -> dict[str, Any]:
    """Check the ±10% price band without silently clamping a bad print."""

    if contract_price is None or reference_price is None:
        return {
            "band_pct": float(band_pct),
            "contract_price": contract_price,
            "reference_price": reference_price,
            "deviation_pct": None,
            "within_band": None,
            "usable_for_signal": False,
            "reason": "合约价或参考价缺失，价格带无法校验",
        }
    if reference_price <= 0:
        return {
            "band_pct": float(band_pct),
            "contract_price": contract_price,
            "reference_price": reference_price,
            "deviation_pct": None,
            "within_band": None,
            "usable_for_signal": False,
            "reason": "参考价非正，价格带无法校验",
        }
    deviation = (float(contract_price) / float(reference_price) - 1.0) * 100.0
    within = abs(deviation) <= float(band_pct)
    return {
        "band_pct": float(band_pct),
        "contract_price": float(contract_price),
        "reference_price": float(reference_price),
        "deviation_pct": deviation,
        "within_band": within,
        "usable_for_signal": within,
        "reason": "价格带内" if within else f"合约价偏离参考价 {deviation:.2f}%，超出 ±{band_pct:g}% 价格带",
    }


def _spot_value(spot: Any) -> float | None:
    if isinstance(spot, Mapping):
        for key in ("last", "close", "price", "adjusted_close"):
            value = spot.get(key)
            if value is not None:
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
        return None
    if spot is None:
        return None
    try:
        return float(spot)
    except (TypeError, ValueError):
        return None


def select_price(
    row: Mapping[str, Any],
    *,
    spot: Any = None,
    now: datetime | None = None,
    band_pct: float = 10.0,
) -> dict[str, Any]:
    """Choose the price used for signals, honoring US primary and price band.

    - US cash session open: US spot price wins; the contract is reference only.
    - US session closed: contract price is used if inside ±10% of the last US
      close, otherwise the stale spot close is kept and the breach is flagged.
    - Non-US rows: contract price, no band (no spot reference exists).
    """

    market_type = _market_type(row)
    contract = row.get("last")
    try:
        contract_price = None if contract is None else float(contract)
    except (TypeError, ValueError):
        contract_price = None
    spot_price = _spot_value(spot)
    session = us_session_state(now)

    if market_type not in US_SPOT_TYPES:
        return {
            "price": contract_price,
            "price_source": "okx" if market_type in CRYPTO_TYPES else "okx_tradfi",
            "contract_price": contract_price,
            "spot_price": spot_price,
            "session": session,
            "band": None,
            "used_contract": contract_price is not None,
            "reason": "非美股个股/ETF，无美股现货参考",
        }

    if spot_price is None:
        return {
            "price": contract_price,
            "price_source": "okx_tradfi",
            "contract_price": contract_price,
            "spot_price": None,
            "session": session,
            "band": None,
            "used_contract": contract_price is not None,
            "reason": "美股现货缺失：退场合约价并标记缺口，不伪造现货",
            "spot_missing": True,
        }

    if session["is_open"]:
        return {
            "price": spot_price,
            "price_source": "us_stock_primary",
            "contract_price": contract_price,
            "spot_price": spot_price,
            "session": session,
            "band": price_band_check(contract_price, spot_price, band_pct=band_pct),
            "used_contract": False,
            "reason": "美股交易时段：美股现货为主，TradFi 仅参考",
        }

    band = price_band_check(contract_price, spot_price, band_pct=band_pct)
    if band["usable_for_signal"]:
        return {
            "price": contract_price,
            "price_source": "okx_tradfi",
            "contract_price": contract_price,
            "spot_price": spot_price,
            "session": session,
            "band": band,
            "used_contract": True,
            "reason": "美股非交易时段：合约价在 ±10% 价格带内，用作价格敞口参考",
        }
    return {
        "price": spot_price,
        "price_source": "us_stock_primary_last_close",
        "contract_price": contract_price,
        "spot_price": spot_price,
        "session": session,
        "band": band,
        "used_contract": False,
        "reason": "美股非交易时段但合约价超出 ±10% 价格带：保留最近美股收盘并标记异常",
        "band_breach": True,
    }
