"""Discover OKX equity derivatives (TradFi swaps) and top-cap crypto swaps.

Research-only: reads public endpoints, writes an artifact and (optionally) two
universe files.  It never touches data/ or places an order.  Every field is
copied from the exchange response; nothing is estimated here.
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://www.okx.com"
STABLE = {"USDT", "USDC", "DAI", "FDUSD", "USDE", "PYUSD", "TUSD", "USDD", "USDG"}
# US equity tickers currently listed as USDT-margined swaps on OKX.  The API
# does not tag the TradFi business line, so the set is explicit and reviewable.
EQUITY_TICKERS = {
    "AAPL", "AMD", "AMZN", "AVGO", "COIN", "GOOGL", "INTC", "JPM", "META", "MSFT",
    "MSTR", "NFLX", "NVDA", "ORCL", "PLTR", "QQQ", "SPY", "TSLA",
}


def _get(path: str, **params):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "inv-trend-research/1"})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("code") not in ("0", 0):
        raise RuntimeError(f"OKX error {payload.get('code')}: {payload.get('msg')}")
    return payload.get("data") or []


def _spec(item: dict) -> dict:
    listed = item.get("listTime")
    return {
        "instId": item.get("instId"),
        "instType": item.get("instType"),
        "base": (item.get("instId") or "").split("-")[0],
        "settleCcy": item.get("settleCcy"),
        "ctVal": item.get("ctVal"),
        "ctValCcy": item.get("ctValCcy"),
        "lotSz": item.get("lotSz"),
        "minSz": item.get("minSz"),
        "tickSz": item.get("tickSz"),
        "maxLever": item.get("lever"),
        "state": item.get("state"),
        "listTime": (
            datetime.fromtimestamp(int(listed) / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            if listed else None
        ),
    }


def _candles_ok(inst_id: str) -> dict:
    try:
        rows = _get("/api/v5/market/candles", instId=inst_id, bar="1Dutc", limit="3")
        return {"ok": bool(rows), "bars": len(rows),
                "last_bar": (
                    datetime.fromtimestamp(int(rows[0][0]) / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")
                    if rows else None
                )}
    except Exception as exc:  # noqa: BLE001 - a probe failure must be reported, not raised
        return {"ok": False, "error": str(exc)}


def _top_crypto(limit: int) -> list[dict]:
    url = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd"
           "&order=market_cap_desc&per_page=100&page=1")
    request = urllib.request.Request(url, headers={"User-Agent": "inv-trend-research/1"})
    with urllib.request.urlopen(request, timeout=25) as response:
        rows = json.loads(response.read().decode("utf-8"))
    picked = []
    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        if not symbol or symbol in STABLE:
            continue
        picked.append({
            "symbol": symbol,
            "name": row.get("name"),
            "market_cap_usd": row.get("market_cap"),
            "rank": row.get("market_cap_rank"),
        })
        if len(picked) >= limit:
            break
    return picked


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--crypto-limit", type=int, default=10)
    parser.add_argument("--output", default="artifacts/OKX标的目录_v1.json")
    parser.add_argument("--write-universes", action="store_true")
    args = parser.parse_args()

    swaps = [_spec(item) for item in _get("/api/v5/public/instruments", instType="SWAP")]
    live = [item for item in swaps if item["state"] == "live"]

    equity = sorted(
        (item for item in live if item["base"] in EQUITY_TICKERS and item["instId"].endswith("-USDT-SWAP")),
        key=lambda item: item["instId"],
    )
    crypto_market = _top_crypto(args.crypto_limit)
    crypto_inst = {item["instId"] for item in live if item["instId"].endswith("-USDT-SWAP")}
    crypto = []
    for row in crypto_market:
        inst_id = row["symbol"] + "-USDT-SWAP"
        if inst_id not in crypto_inst:
            row["okx_instId"] = None
            row["note"] = "OKX 无对应 USDT 永续"
            continue
        row["okx_instId"] = inst_id
        crypto.append(row)

    for item in equity:
        item["candles"] = _candles_ok(item["instId"])
    for row in crypto:
        if row.get("okx_instId"):
            row["candles"] = _candles_ok(row["okx_instId"])

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {"instruments": BASE + "/api/v5/public/instruments?instType=SWAP",
                   "market_cap": "coingecko /coins/markets order=market_cap_desc"},
        "equity_swaps": equity,
        "crypto_top": crypto,
        "counts": {"equity": len(equity), "crypto": len(crypto)},
        "notes": [
            "股票衍生品为 USDT 本位永续，ctVal/ctValCcy 已按交易所返回值记录",
            "加密前 10 已剔除稳定币；FIGR_HELOC 等代币化基金按市值排名出现但不在交易清单",
            "全部为研究口径，不含下单",
        ],
    }
    target = ROOT / args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.write_universes:
        stamp = summary["generated_at"][:10].replace("-", "")
        universes = ROOT / "config" / "universes"
        universes.mkdir(parents=True, exist_ok=True)
        equity_yaml = ["id: okx_股票衍生品_" + stamp, "as_of: " + summary["generated_at"],
                       "source: " + summary["source"]["instruments"], "members:"]
        for item in equity:
            equity_yaml.append(f"  - instId: {item['instId']}")
            equity_yaml.append(f"    ctVal: {item['ctVal']}")
            equity_yaml.append(f"    lotSz: {item['lotSz']}")
            equity_yaml.append(f"    tickSz: {item['tickSz']}")
        crypto_yaml = ["id: 加密前10_" + stamp, "as_of: " + summary["generated_at"],
                       "source: coingecko market_cap_desc", "members:"]
        for row in crypto:
            if not row.get("okx_instId"):
                continue
            crypto_yaml.append(f"  - symbol: {row['symbol']}")
            crypto_yaml.append(f"    instId: {row['okx_instId']}")
            crypto_yaml.append(f"    market_cap_rank: {row['rank']}")
        (universes / f"OKX股票衍生品_{stamp}.yaml").write_text("\n".join(equity_yaml) + "\n", encoding="utf-8")
        (universes / f"加密前10_{stamp}.yaml").write_text("\n".join(crypto_yaml) + "\n", encoding="utf-8")

    print(json.dumps({
        "equity": [item["instId"] for item in equity],
        "crypto": [(row["symbol"], row.get("okx_instId"), row.get("rank")) for row in crypto],
        "counts": summary["counts"],
    }, ensure_ascii=False, indent=2))
    print("written:", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
