/** 数据更新时间标识：按市场显示 as_of、数据源、是否滞后。 */
import { MARKET_ORDER, MARKETS } from "../core/constants.js";
import { formatDate, formatRelativeTime } from "../core/format.js";
import { h } from "../core/dom.js";

export function freshnessState(market) {
  if (!market || !market.as_of) return { tone: "stale", text: "无数据", detail: "该市场快照缺失" };
  const expected = market.expected_trading_day ?? null;
  const stale = Boolean(expected) && formatDate(market.as_of) < formatDate(expected);
  const suffix = stale ? " · 滞后" : " · 最新";
  return {
    tone: stale ? "stale" : "fresh",
    text: formatDate(market.as_of) + suffix,
    detail: "最近交易日 " + (formatDate(expected) || "未知"),
  };
}

export function renderFreshnessBadge(meta) {
  const markets = meta?.markets ?? {};
  const items = MARKET_ORDER.filter((key) => markets[key]).map((key) => {
    const market = markets[key];
    const state = freshnessState(market);
    const missing = market.missing_fields ?? [];
    const title = `${MARKETS[key].label} · ${state.detail} · 源 ${market.source ?? "未知"} · 时区 ${market.timezone ?? "未知"} · ${market.rows ?? 0} 条`
      + (missing.length ? ` · 缺口 ${missing.join("、")}` : "");
    return h("span", { class: "freshness", title },
      h("span", { class: "dot" + (state.tone === "stale" ? " dot--stale" : ""), "aria-hidden": "true" }),
      h("span", { text: MARKETS[key].label + " " + state.text }),
      missing.length ? h("span", { class: "chip chip--warn", text: `缺 ${missing.length} 项` }) : null,
    );
  });
  return h("div", { class: "freshness-group", style: "display:flex;gap:12px;flex-wrap:wrap;align-items:center" },
    ...items,
    meta?.generated_at ? h("span", { class: "freshness", text: "快照更新 " + formatRelativeTime(meta.generated_at) }) : null,
  );
}
