"""CLI: 把决策面板产物转成 paper 订单意图；显式确认才落单。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.adapters.execution.paper_router import (
    PaperOrder,
    PaperRouter,
    plan_from_payload,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="面板决策 -> paper 订单意图")
    parser.add_argument("--decisions", default=str(ROOT / "deliverables" / "美股前100指标数据.json"))
    parser.add_argument("--out", default="")
    parser.add_argument("--max-age-days", type=int, default=4)
    parser.add_argument("--allow-stale", action="store_true")
    parser.add_argument("--confirm", action="store_true", help="真正写入 paper 账本")
    parser.add_argument("--state", default=str(ROOT / "data" / "paper" / "state.json"))
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.decisions).read_text(encoding="utf-8"))
    plan = plan_from_payload(payload, max_age_days=args.max_age_days)
    out = Path(args.out) if args.out else ROOT / "data" / "paper" / f"intents_{plan['as_of']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    result = {"ok": True, "out": str(out), "intents": len(plan["intents"]), "stale": plan["stale"]}
    if args.confirm:
        if plan["stale"] and not args.allow_stale:
            print(json.dumps({**result, "ok": False, "error": f"数据已过期 {plan['age_days']} 天"}, ensure_ascii=False))
            return 2
        router = PaperRouter(args.state, allow_trading=True)
        prices = {str(row.get("symbol")): row.get("close") for row in payload.get("rows") or []}
        filled = []
        for intent in plan["intents"]:
            price = prices.get(intent["symbol"])
            if not price:
                continue
            filled.append(router.submit(PaperOrder(intent["client_order_id"], intent["symbol"], intent["side"], intent["qty"]), price=float(price)))
        result["filled"] = len(filled)
        result["positions"] = router.positions()
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
