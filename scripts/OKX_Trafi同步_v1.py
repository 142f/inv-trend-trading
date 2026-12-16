"""OKX Trafi（TradFi）行情同步：合约清单 + 行情 + 资金费率 + K 线，写本地快照。

只读 OKX 公共接口，不下单、不写 data/。默认写 artifacts/okx_trafi/。
可增量：K 线按 ts 合并，重复执行幂等；失败重试 + 端点级限流退避内建在客户端里。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inv_trend.data.okx_trafi import (  # noqa: E402
    DEFAULT_RETRIES,
    HttpTransport,
    OkxTrafiClient,
    TrafiError,
    TrafiSnapshotStore,
    TrafiTransportError,
    collect,
    sync,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="同步 OKX Trafi 行情到本地快照")
    parser.add_argument("--inst-types", nargs="+", default=["SWAP", "FUTURES"],
                        help="OKX instType；Trafi 股票衍生品分布在 SWAP（永续）与 FUTURES（XPERP 远期）")
    parser.add_argument("--crypto-limit", type=int, default=20, help="加密市值前 N（CoinGecko，剔除稳定币/封装资产后）")
    parser.add_argument("--candle-bar", default="1Dutc", help="K 线周期；美股对齐用 UTC 日切")
    parser.add_argument("--candle-limit", type=int, default=0, help="每个标的拉多少根 K 线；0=不拉")
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--proxy", default=None, help="HTTP(S) 代理，例如 http://127.0.0.1:7897")
    parser.add_argument("--offline", action="store_true", help="不联网，只打印本地快照状态")
    parser.add_argument("--dry-run", action="store_true", help="只采集不落盘")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    store = TrafiSnapshotStore(root=ROOT)
    if args.offline:
        snapshot = store.load_latest()
        if snapshot is None:
            print(json.dumps({"ok": False, "reason": "未找到本地快照 " + str(store.latest_path)},
                             ensure_ascii=False))
            return 2
        print(json.dumps({
            "ok": True,
            "latest": str(store.latest_path),
            "generated_at_utc8": snapshot.get("generated_at_utc8"),
            "counts": snapshot.get("counts"),
            "gaps": len(snapshot.get("gaps") or []),
        }, ensure_ascii=False))
        return 0

    client = OkxTrafiClient(transport=HttpTransport(proxy=args.proxy, timeout=args.timeout),
                            retries=args.retries)
    try:
        if args.dry_run:
            snapshot = collect(client, inst_types=tuple(args.inst_types),
                               crypto_limit=args.crypto_limit)
            summary = {"ok": True, "dry_run": True, "counts": snapshot["counts"],
                       "gaps": snapshot["gaps"], "client_calls": client.calls}
        else:
            snapshot = sync(store, client, inst_types=tuple(args.inst_types),
                            crypto_limit=args.crypto_limit, candle_bar=args.candle_bar,
                            candle_limit=args.candle_limit)
            summary = {
                "ok": True,
                "generated_at_utc8": snapshot.get("generated_at_utc8"),
                "counts": snapshot["counts"],
                "inst_types": snapshot.get("inst_types"),
                "gaps": len(snapshot.get("gaps") or []),
                "snapshot_paths": snapshot.get("snapshot_paths"),
                "cursor": snapshot.get("cursor"),
                "pruned": len(snapshot.get("pruned") or []),
            }
    except (TrafiError, TrafiTransportError) as exc:
        print(json.dumps({"ok": False, "reason": str(exc),
                          "hint": "接口不可达/未上线：不填模拟数据，页面显示缺口说明"},
                         ensure_ascii=False))
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
