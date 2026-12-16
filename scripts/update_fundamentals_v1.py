"""Refresh SEC EDGAR fundamentals for the US universe.

No API key is used.  Raw companyfacts JSON is cached for replay; normalized
per-share values are written to artifacts/fundamentals/latest.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.data.fundamentals import SecEdgarClient  # noqa: E402


def _load(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _latest_us_snapshot() -> Path:
    candidates = []
    for path in list((ROOT / "data" / "snapshots").glob("20*")) + list((ROOT / "data" / "snapshots").glob("_us_*")):
        if (path / "quotes.json").is_file() and (path / "meta.json").is_file():
            if "US" in (_load(path / "meta.json").get("markets") or {}):
                candidates.append(path)
    if not candidates:
        raise SystemExit("no US snapshot found")
    return max(candidates, key=lambda path: (str(_load(path / "quotes.json").get("as_of") or ""),
                                             path.name.startswith("_")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SEC EDGAR 基本面同步")
    parser.add_argument("--symbols", default="", help="逗号分隔；空=美股快照全部")
    parser.add_argument("--out", default=str(ROOT / "artifacts" / "fundamentals" / "latest.json"))
    parser.add_argument("--raw-dir", default=str(ROOT / "artifacts" / "fundamentals" / "raw"))
    args = parser.parse_args(argv)

    snapshot = _latest_us_snapshot()
    quotes = _load(snapshot / "quotes.json")
    us_rows = [row for row in quotes.get("rows") or [] if row.get("market") == "US"]
    prices = {row["symbol"]: row.get("close") for row in us_rows}
    symbols = [item.strip().upper() for item in args.symbols.split(",") if item.strip()]         or [row["symbol"] for row in us_rows]
    client = SecEdgarClient()
    payload = client.fetch_fundamentals(symbols, prices, raw_dir=args.raw_dir)
    payload["snapshot"] = str(snapshot.relative_to(ROOT))
    payload["as_of"] = quotes.get("as_of")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "out": str(out),
        "snapshot": payload["snapshot"],
        "as_of": payload["as_of"],
        "counts": payload["counts"],
        "gaps": payload["gaps"][:5],
        "client_calls": client.calls,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
