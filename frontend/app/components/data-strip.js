/** 页面数据条：来源 / 口径 / 截止时间集中一处，逐市场标注滞后与缺口。 */
import { MARKETS, NULL_TEXT } from "../core/constants.js";
import { formatDateTime, formatRelativeTime } from "../core/format.js";
import { h } from "../core/dom.js";
import { renderFreshnessBadge } from "./freshness-badge.js";

export function renderSourceList(sources) {
  return h("ul", { class: "source-list" }, ...(sources ?? []).map((source) => h("li", {},
    h("strong", { text: source.name ?? source.id ?? "未知来源" }),
    h("span", { class: "muted", text: ` · 字段 ${(source.fields ?? []).join(" / ") || NULL_TEXT}` }),
    h("span", { class: "muted", text: ` · ${source.license ?? "许可未知"}` }),
  )));
}

/**
 * @param {object|null} meta /api/meta 响应
 * @param {{source?: string|null, adjust?: string|null, asOf?: string|null, extra?: Array}} options 页面级补充口径
 */
export function renderDataStrip(meta, { source = null, adjust = null, asOf = null, extra = [] } = {}) {
  if (!meta) {
    return h("div", { class: "data-strip", role: "group", "aria-label": "数据来源与截止时间" },
      h("span", { class: "chip chip--warn", text: "快照元数据不可用" }));
  }
  const facts = [
    source ? h("span", { class: "data-strip__item", text: `源 ${source}` }) : null,
    adjust ? h("span", { class: "data-strip__item", text: `口径 ${adjust}` }) : null,
    asOf ? h("span", { class: "data-strip__item", text: `截止 ${asOf}` }) : null,
    ...extra,
    h("span", { class: "data-strip__item", title: formatDateTime(meta.generated_at), text: `快照 ${formatRelativeTime(meta.generated_at)}` }),
    h("span", { class: "data-strip__item", text: `标的 ${meta.universe_count ?? NULL_TEXT}` }),
  ].filter(Boolean);
  const more = (meta.sources?.length || meta.notes?.length)
    ? h("details", { class: "data-strip__more" },
        h("summary", { text: "来源与口径说明" }),
        renderSourceList(meta.sources),
        h("ul", { class: "source-list" }, ...(meta.notes ?? []).map((note) => h("li", { text: note }))),
        h("span", { class: "muted", text: `schema v${meta.schema_version ?? "?"} · 快照日 ${meta.as_of ?? NULL_TEXT} · 时区显示统一 ${MARKETS.A.tz}（UTC+8）` }),
      )
    : null;
  return h("div", { class: "data-strip", role: "group", "aria-label": "数据来源与截止时间" },
    renderFreshnessBadge(meta),
    h("div", { class: "data-strip__facts" }, ...facts),
    more,
  );
}

export function marketMetaOf(meta, market) {
  const markets = meta?.markets ?? {};
  return Object.fromEntries(Object.entries(markets).map(([key, value]) => [key.toUpperCase(), value]))[String(market).toUpperCase()] ?? null;
}

