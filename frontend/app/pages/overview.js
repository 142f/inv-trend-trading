/** 页面：行情总览。L1 指数卡片（结论）→ L2 全市场行情表（依据）→ L3 行下钻到详情。 */
import { MARKET_ORDER, MARKETS, QUOTE_LIMIT } from "../core/constants.js";
import { api } from "../core/http.js";
import { formatAmplitudePct, formatPercent, formatPrice, formatSigned, formatVolume, marketLabel, priceDigits, trendArrow, trendClass } from "../core/format.js";
import { fragment, h } from "../core/dom.js";
import { readPref, writePref } from "../core/prefs.js";
import { replaceQuery } from "../core/router.js";
import { renderDataStrip } from "../components/data-strip.js";
import { renderSparkline } from "../components/sparkline.js";
import { renderEmptyState, renderErrorBox, renderSkeletonCards, renderSkeletonTable } from "../components/states.js";
import { COLUMNS, filterRows, renderQuoteTable } from "../components/quote-table.js";

function indexCard(index, spark) {
  const digits = priceDigits(index);
  const cls = trendClass(index.change_pct);
  const klineHref = `#/kline/${index.market}/${encodeURIComponent(index.symbol)}`;
  return h("article", { class: "quote-card" },
    h("div", { class: "quote-card__name" },
      h("span", { text: index.name ?? index.symbol }),
      h("span", { class: "badge", title: `${marketLabel(index.market)} · 源 ${index.source ?? "未知"}`, text: marketLabel(index.market) }),
    ),
    h("a", { class: `quote-card__price num ${cls}`, href: klineHref, text: formatPrice(index.close, digits) }),
    h("div", { class: `num ${cls}`, text: `${trendArrow(index.change_pct)} ${formatPercent(index.change_pct)} · ${formatSigned(index.change, digits)}` }),
    h("dl", { class: "quote-card__meta" },
      h("div", {}, h("dt", { text: "振幅" }), h("dd", { class: "num", text: formatAmplitudePct(index.high, index.low, index.prev_close) })),
      h("div", {}, h("dt", { text: "成交额" }), h("dd", { class: "num", text: formatVolume(index.turnover) })),
    ),
    spark.ok
      ? renderSparkline(spark.closes, { width: 96, height: 24, label: `${index.name ?? index.symbol} 近 5 日走势` })
      : h("span", { class: "spark spark--empty", role: "img", "aria-label": "近 5 日走势不可用", text: `走势不可用：${spark.reason}` }),
  );
}

export async function renderOverview(mount, { meta, navigate, query = {}, announce }) {
  const page = h("div", { class: "page page--overview" });
  mount.replaceChildren(page);
  page.append(renderDataStrip(meta));

  const cards = h("div", { class: "grid grid--cards", id: "index-cards" });
  const filters = h("div", { class: "seg", role: "group", "aria-label": "市场筛选" });
  const count = h("span", { class: "muted" });
  const tableHost = h("div");
  page.append(
    h("section", { class: "card", "aria-labelledby": "overview-index-title" },
      h("div", { class: "card__title" }, h("h1", { id: "overview-index-title", text: "行情总览" }), h("span", { class: "muted", text: "指数快照 · 今日" })),
      cards,
    ),
    h("section", { class: "card", "aria-labelledby": "overview-table-title" },
      h("div", { class: "card__title" }, h("h2", { id: "overview-table-title", text: "全市场行情" }), filters),
      h("div", { class: "toolbar" }, count),
      tableHost,
    ),
  );

  // 视图状态优先级：链接 query > 本地偏好 > 默认值；变更时同时写回两处。
  const marketPref = readPref("overview", "market", "ALL");
  const sortPref = readPref("overview", "sort", { key: "change_pct", direction: "desc" });
  const validSort = (key) => COLUMNS.some((col) => col.key === key);
  let market = ["ALL", ...MARKET_ORDER].includes(query.market) ? query.market : (["ALL", ...MARKET_ORDER].includes(marketPref) ? marketPref : "ALL");
  const tableState = {
    key: validSort(query.sort) ? query.sort : (validSort(sortPref?.key) ? sortPref.key : "change_pct"),
    direction: ["asc", "desc"].includes(query.dir) ? query.dir : (["asc", "desc"].includes(sortPref?.direction) ? sortPref.direction : "desc"),
  };
  const syncView = () => {
    writePref("overview", "market", market);
    writePref("overview", "sort", { ...tableState });
    replaceQuery({ market: market === "ALL" ? undefined : market, sort: tableState.key, dir: tableState.direction });
  };

  let rows = [];
  let table = null;
  const paintTable = () => {
    const visible = filterRows(rows, { market });
    count.textContent = `共 ${visible.length} 条`;
    if (!visible.length) {
      table = null;
      tableHost.replaceChildren(renderEmptyState("该市场暂无标的", "切换市场筛选，或稍后重试。"));
      return;
    }
    // 表格实例只创建一次：筛选/排序只换数据，不重建 DOM
    if (!table) {
      table = renderQuoteTable(visible, {
        sort: tableState,
        deferPaint: true,
        onSortChange: (next) => { tableState.key = next.key; tableState.direction = next.direction; syncView(); },
        onSelect: (row) => navigate(`#/stock/${row.market}/${encodeURIComponent(row.symbol)}`),
      });
      tableHost.replaceChildren(table);
      table.repaint();
    } else {
      table.setRows(visible);
    }
  };
  for (const [key, label] of [["ALL", "全部"], ...MARKET_ORDER.map((k) => [k, MARKETS[k].label])]) {
    filters.append(h("button", {
      type: "button", text: label, "data-market": key, "aria-pressed": market === key ? "true" : "false",
      onclick: (event) => {
        market = key;
        for (const button of filters.children) button.setAttribute("aria-pressed", button === event.currentTarget ? "true" : "false");
        syncView();
        paintTable();
      },
    }));
  }

  async function load() {
    table = null;
    cards.replaceChildren(fragment(...renderSkeletonCards(4, 96)));
    tableHost.replaceChildren(renderSkeletonTable());
    count.textContent = "加载中…";
    try {
      const payload = await api.quotes({ limit: QUOTE_LIMIT });
      rows = payload.rows ?? [];
      const indices = payload.indices ?? [];
      const sparks = await Promise.all(indices.map((index) => api.kline(index.market, index.symbol, { limit: 5 })
        .then((kline) => ({ ok: true, closes: (kline.bars ?? []).map((bar) => bar.close) }))
        .catch((error) => ({ ok: false, reason: error.message }))));
      cards.replaceChildren(fragment(...indices.map((index, position) => indexCard(index, sparks[position]))));
      if (!indices.length) cards.replaceChildren(renderEmptyState("指数数据不可用", "本次快照未包含指数行情。"));
      paintTable();
      announce?.(`行情已更新，共 ${rows.length} 条`);
    } catch (error) {
      cards.replaceChildren(renderErrorBox(error.message, { title: "指数加载失败", onRetry: load }));
      tableHost.replaceChildren(renderErrorBox(error.message, { title: "行情加载失败", onRetry: load }));
      count.textContent = "加载失败";
      announce?.(`行情加载失败：${error.message}`);
    }
  }
  await load();
}
