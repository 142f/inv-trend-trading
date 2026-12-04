/** 相对强弱基准：按市场取快照内指数，优先用约定基准，缺失时回退到该市场首个指数。 */
import { BENCHMARKS } from "./constants.js";

export function pickBenchmark(indices, market, preferred = BENCHMARKS) {
  const list = (indices ?? []).filter((row) => row?.market === market);
  return list.find((row) => row.symbol === preferred[market]) ?? list[0] ?? null;
}
