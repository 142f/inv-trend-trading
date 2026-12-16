"""Build the data-source extension report from locally refreshed snapshots.

Preconditions: OKX TradFi snapshot and the US snapshot have been refreshed by
their own CLIs.  This script never fetches the network; it refuses to compute
indicators for a source whose freshness gate fails.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.data.freshness import bar_freshness, freshness_report  # noqa: E402
from inv_trend.data.indicators import portfolio_metrics, trend_metrics, value_metrics  # noqa: E402
from inv_trend.data.source_adapters import validate_rows  # noqa: E402
from inv_trend.data.trafi_routing import (  # noqa: E402
    build_overlap_table,
    select_price,
    tradfi_availability,
)


def _load(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _latest_snapshot(root: Path) -> Path:
    candidates = []
    candidates_root = root / "data" / "snapshots"
    for path in list(candidates_root.glob("20*")) + list(candidates_root.glob("_us_*")):
        if (path / "quotes.json").is_file() and (path / "meta.json").is_file():
            meta = _load(path / "meta.json")
            if "US" in (meta.get("markets") or {}):
                candidates.append(path)
    if not candidates:
        raise SystemExit("no US snapshot found under data/snapshots")

    def _as_of(path: Path) -> str:
        return str(_load(path / "quotes.json").get("as_of") or "")

    return max(candidates, key=lambda path: (_as_of(path), path.name.startswith("_")))


def _tradfi_bars(path: Path) -> list[dict[str, Any]]:
    payload = _load(path)
    result = []
    for raw in payload.get("bars") or []:
        if len(raw) < 6:
            continue
        if len(raw) >= 9 and str(raw[8]) != "1":
            continue  # 未完成 K 线不进指标
        result.append({
            "date": datetime.fromtimestamp(float(raw[0]) / 1000.0, tz=timezone.utc).date().isoformat(),
            "open": raw[1], "high": raw[2], "low": raw[3], "close": raw[4], "volume": raw[5],
        })
    return result


def _us_bars(path: Path) -> list[dict[str, Any]]:
    payload = _load(path)
    return list(payload.get("bars") or [])


def _choose_inst(decision: dict[str, Any]) -> str | None:
    ids = list(decision.get("inst_ids") or [])
    perps = [item for item in ids if item.upper().endswith("-USDT-SWAP")]
    return (perps or ids or [None])[0]


def _signal(trend: dict[str, Any] | None) -> str:
    if not trend or trend.get("trend_score") is None:
        return "数据不足"
    if trend.get("breakout_55"):
        return "突破"
    if trend.get("above_sma_20") and trend.get("above_sma_50") and trend.get("above_sma_200") \
            and (trend.get("momentum_60_pct") or 0) > 0:
        return "多头排列"
    if trend.get("above_sma_200") is False and (trend.get("momentum_60_pct") or 0) < 0:
        return "回避"
    if (trend.get("trend_score") or 0) >= 60:
        return "观察"
    return "中性"


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _value_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    us_rows = [row for row in rows if row["route"] == "us_primary"]
    values = [row.get("value") or {} for row in us_rows]
    statuses = {"complete": 0, "partial": 0, "unavailable": 0}
    for value in values:
        statuses[str(value.get("status") or "unavailable")] = statuses.get(str(value.get("status") or "unavailable"), 0) + 1
    pe = [float(value["valuation"]["pe"]) for value in values
          if value.get("valuation") and value["valuation"].get("pe") is not None]
    fcf = [float(value["fcf_yield_pct"]) for value in values if value.get("fcf_yield_pct") is not None]
    dividend = [float(value["dividend_yield_pct"]) for value in values
                if value.get("dividend_yield_pct") is not None]
    margin = [float(value["margin_of_safety_pct"]) for value in values
              if value.get("margin_of_safety_pct") is not None]
    positive = [row["symbol"] for row in us_rows
                if (row.get("value") or {}).get("margin_of_safety_pct") is not None
                and (row["value"]["margin_of_safety_pct"] or 0) > 0]
    return {
        "status_counts": statuses,
        "median_pe": _median(pe),
        "median_fcf_yield_pct": _median(fcf),
        "median_dividend_yield_pct": _median(dividend),
        "median_margin_of_safety_pct": _median(margin),
        "positive_margin_symbols": positive,
        "assumptions": {"discount_rate": 0.10, "growth_rate": 0.03,
                        "model": "owner earnings = FCF/share; intrinsic = FCF*(1+g)/(r-g)"},
    }


def _extras_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    us_rows = [row for row in rows if row["route"] == "us_primary"]
    earnings_ok = sum(1 for row in us_rows
                      if ((row.get("us_extras") or {}).get("earnings") or {}).get("status") == "ok")
    prepost_ok = sum(1 for row in us_rows
                     if ((row.get("us_extras") or {}).get("prepost") or {}).get("status") == "ok")
    upcoming = []
    for row in us_rows:
        earnings = ((row.get("us_extras") or {}).get("earnings") or {})
        if earnings.get("status") == "ok" and earnings.get("earnings_date"):
            upcoming.append({"symbol": row["symbol"], "earnings_date": earnings["earnings_date"],
                             "is_estimate": earnings.get("is_estimate")})
    return {
        "count": len(us_rows),
        "earnings_ok": earnings_ok,
        "prepost_ok": prepost_ok,
        "missing": len(us_rows) - min(earnings_ok, prepost_ok),
        "upcoming": sorted(upcoming, key=lambda item: item["earnings_date"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据源扩展验收报告")
    parser.add_argument("--out", default=str(ROOT / "artifacts" / "data_source_extension" / "report_v1.json"))
    parser.add_argument("--now", default=None, help="测试用固定时钟 ISO8601")
    parser.add_argument("--fundamentals", default=str(ROOT / "artifacts" / "fundamentals" / "latest.json"))
    parser.add_argument("--us-extras", default=str(ROOT / "artifacts" / "us_extras" / "latest.json"))
    args = parser.parse_args(argv)

    now = datetime.fromisoformat(args.now) if args.now else datetime.now(timezone.utc)
    snapshot_dir = _latest_snapshot(ROOT)
    meta = _load(snapshot_dir / "meta.json")
    quotes = _load(snapshot_dir / "quotes.json")
    trafi = _load(ROOT / "artifacts" / "okx_trafi" / "latest.json")
    fundamentals_path = Path(args.fundamentals)
    fundamentals = _load(fundamentals_path) if fundamentals_path.is_file() else {"rows": {}, "gaps": []}
    extras_path = Path(args.us_extras)
    us_extras = _load(extras_path) if extras_path.is_file() else {"rows": {}, "gaps": []}
    us_rows = [row for row in quotes.get("rows") or [] if row.get("market") == "US"]
    us_symbols = {row["symbol"] for row in us_rows}
    us_quotes = {row["symbol"]: row for row in us_rows}

    overlap = build_overlap_table(trafi.get("rows") or [], us_symbols,
                                  tradfi_available=tradfi_availability("CN")["available"])
    trafi_fresh = freshness_report(trafi.get("generated_at_utc"), now=now, max_age_hours=24,
                                   label="okx_trafi")
    us_generated = meta.get("generated_at")
    us_fresh = freshness_report(us_generated, now=now, max_age_hours=48, label="us_snapshot")
    fundamentals_fresh = freshness_report(fundamentals.get("generated_at_utc"), now=now,
                                           max_age_hours=168, label="fundamentals")
    extras_fresh = freshness_report(us_extras.get("generated_at_utc"), now=now,
                                    max_age_hours=24, label="us_extras")

    enriched: list[dict[str, Any]] = []
    for item in overlap["rows"]:
        symbol = item["symbol"]
        base_row = next((row for row in trafi.get("rows") or []
                         if (row.get("spot_symbol") or row.get("code")) == symbol), None) or {}
        quote = us_quotes.get(symbol)
        selected = select_price(base_row, spot=quote, now=now)
        bars: list[dict[str, Any]] = []
        bars_source = None
        if item["route"] == "us_primary":
            path = snapshot_dir / "kline" / "US" / (symbol + ".json")
            if path.is_file():
                bars = _us_bars(path)
                bars_source = "us_snapshot"
        if not bars:
            inst = _choose_inst(item)
            path = ROOT / "artifacts" / "okx_trafi" / "candles" / "1Dutc" / (str(inst) + ".json")
            if inst and path.is_file():
                bars = _tradfi_bars(path)
                bars_source = "okx_tradfi"
        freshness = bar_freshness(bars, now=now, market="US" if bars_source == "us_snapshot" else "24x7")
        trend = trend_metrics(bars) if freshness["fresh"] else None
        fundamental = (fundamentals.get("rows") or {}).get(symbol) if item["route"] == "us_primary" else None
        valuation_price = (quote or {}).get("close") or selected.get("price")
        value = value_metrics(fundamental, price=valuation_price)
        extras = (us_extras.get("rows") or {}).get(symbol) if item["route"] == "us_primary" else None
        enriched.append({
            **item,
            "us_extras": extras,
            "price": selected.get("price"),
            "price_source": selected.get("price_source"),
            "price_reason": selected.get("reason"),
            "price_band": selected.get("band"),
            "session": selected.get("session"),
            "bars_source": bars_source,
            "bar_freshness": freshness,
            "trend": trend,
            "value": value,
            "signal": _signal(trend),
        })

    def sleeve(route: str) -> dict[str, Any]:
        rows = [item for item in enriched if item["route"] == route]
        metrics = portfolio_metrics([{
            "weight": 1.0,
            "momentum_60_pct": (item["trend"] or {}).get("momentum_60_pct"),
            "volatility_20_pct": (item["trend"] or {}).get("volatility_20_pct"),
            "above_sma_200": (item["trend"] or {}).get("above_sma_200"),
            "trend_score": (item["trend"] or {}).get("trend_score"),
        } for item in rows])
        return {"route": route, "metrics": metrics, "count": len(rows)}

    signals: dict[str, int] = {}
    for item in enriched:
        signals[item["signal"]] = signals.get(item["signal"], 0) + 1
    report = {
        "schema": "data_source_extension/v1",
        "generated_at_utc": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "generated_at_utc8": now.astimezone().isoformat(timespec="seconds"),
        "data_source_capabilities": {
            "us_primary": {"ohlcv": True, "adjusted_close": True, "dividends": True,
                           "earnings_calendar": True, "prepost_prices": True,
                           "fundamentals": "SEC EDGAR companyfacts（年报/季报 filed 日期）"},
            "okx_trafi": {"ohlcv": True, "funding": True, "mark_price": True,
                          "dividends": False, "voting_rights": False, "hours": "7x24"},
        },
        "inputs": {
            "us_snapshot": str(snapshot_dir.relative_to(ROOT)),
            "us_as_of": quotes.get("as_of"),
            "trafi_snapshot": "artifacts/okx_trafi/latest.json",
            "trafi_generated_at_utc8": trafi.get("generated_at_utc8"),
        },
        "phase3_freshness": {"us_snapshot": us_fresh, "okx_trafi": trafi_fresh,
                             "fundamentals": fundamentals_fresh, "us_extras": extras_fresh},
        "data_validation": {
            "us_quotes": validate_rows(us_rows, required=("symbol", "close", "as_of")),
            "tradfi_rows": validate_rows(trafi.get("rows") or [], required=("inst_id", "market_type"),
                                         positive=()),
        },
        "phase1_overlap": {
            "counts": overlap["counts"],
            "us_primary": [item["symbol"] for item in overlap["rows"] if item["route"] == "us_primary"],
            "tradfi_only": [item["symbol"] for item in overlap["rows"] if item["route"] == "tradfi_only"],
            "crypto_top": [item["symbol"] for item in overlap["rows"] if item["route"] == "crypto_top"],
            "rows": enriched,
        },
        "crypto_ranking": {
            "source": "CoinGecko /api/v3/coins/markets order=market_cap_desc",
            "top": trafi.get("crypto_top") or [],
            "excluded": trafi.get("crypto_excluded") or [],
            "no_okx_perp": [gap for gap in trafi.get("gaps") or [] if str(gap.get("field", "")).startswith("crypto:")],
        },
        "phase4_portfolio": {
            "us_primary": sleeve("us_primary"),
            "tradfi_only": sleeve("tradfi_only"),
            "crypto_top": sleeve("crypto_top"),
        },
        "phase4_value": _value_summary(enriched),
        "phase4_us_extras": _extras_summary(enriched),
        "decisions": {"signal_counts": signals},
        "value_metrics_status": "computed" if fundamentals.get("rows") else "unavailable: 未找到 artifacts/fundamentals/latest.json",
        "fundamentals": {
            "source": fundamentals.get("source"),
            "as_of": fundamentals.get("as_of"),
            "counts": fundamentals.get("counts"),
            "gaps": fundamentals.get("gaps") or [],
            "covered_us_primary": sum(1 for item in enriched if item["route"] == "us_primary" and item["value"]["status"] != "unavailable"),
            "us_primary_count": sum(1 for item in enriched if item["route"] == "us_primary"),
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    with (out.parent / "美股重叠处理表_v1.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["symbol", "decision", "route", "primary_source", "secondary_source",
                         "tradfi_usage", "market_types", "inst_ids", "reason"])
        for item in overlap["rows"]:
            writer.writerow([item["symbol"], item["decision"], item["route"], item["primary_source"],
                             item["secondary_source"] or "", item["tradfi_usage"],
                             "|".join(item["market_types"]), "|".join(item["inst_ids"]),
                             item["reason"]])

    with (out.parent / "估值指标_v1.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["symbol", "price", "pe", "fcf_yield_pct", "dividend_yield_pct",
                         "margin_of_safety_pct", "status", "missing"])
        for item in enriched:
            if item["route"] != "us_primary":
                continue
            value = item.get("value") or {}
            writer.writerow([item["symbol"], item.get("price"),
                             (value.get("valuation") or {}).get("pe"),
                             value.get("fcf_yield_pct"), value.get("dividend_yield_pct"),
                             value.get("margin_of_safety_pct"), value.get("status"),
                             "|".join(value.get("missing") or [])])

    perp_symbols = {item["symbol"] for item in overlap["rows"] if item["route"] == "crypto_top"}
    with (out.parent / "加密Top20清单_v1.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["market_cap_rank", "symbol", "name", "market_cap_usd", "okx_perp", "status"])
        for item in trafi.get("crypto_top") or []:
            has_perp = item["symbol"] in perp_symbols
            writer.writerow([item.get("market_cap_rank"), item.get("symbol"), item.get("name"),
                             item.get("market_cap_usd"), "yes" if has_perp else "no",
                             "纳入指标" if has_perp else "无 OKX 永续，记缺口"])
    print(json.dumps({
        "ok": True,
        "out": str(out),
        "us_as_of": quotes.get("as_of"),
        "trafi_at": trafi.get("generated_at_utc8"),
        "freshness": {"us": us_fresh["status"], "trafi": trafi_fresh["status"]},
        "counts": overlap["counts"],
        "signals": signals,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
