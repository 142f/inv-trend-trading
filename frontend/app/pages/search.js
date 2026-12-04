/** 页面：搜索。L1 命中列表（高亮片段 + 市场 + 最近价）→ L2 跳转详情 / K 线。 */
import { api } from "../core/http.js";
import { formatDate, formatPercent, formatPrice, marketLabel, priceDigits, trendArrow, trendClass } from "../core/format.js";
import { h } from "../core/dom.js";
import { replaceQuery } from "../core/router.js";
import { highlightNodes } from "../components/search-box.js";
import { renderEmptyState, renderErrorBox } from "../components/states.js";

export async function renderSearch(mount, { query, navigate }) {
  const page = h("div", { class: "page page--search" });
  mount.replaceChildren(page);
  // 路由把整个 query 对象传给页面；兼容字符串与对象两种入参，避免把对象写进输入框。
  const initial = typeof query === "string" ? query : (query?.q ?? "");
  const input = h("input", {
    type: "search", placeholder: "输入代码或名称，如 AAPL / 600519 / 00700", "aria-label": "搜索股票",
    autocomplete: "off", value: initial,
  });
  const results = h("div", { "aria-live": "polite" });
  page.append(h("section", { class: "card" },
    h("div", { class: "card__title" }, h("h1", { text: "搜索" }), h("span", { class: "muted", text: "代码或名称 · 全市场" })),
    h("div", { class: "search-box search-box--wide" }, input),
    results,
  ));

  const run = async () => {
    const q = input.value.trim();
    // 关键字同步到 hash query：复制链接即还原搜索词
    replaceQuery({ q: q || undefined });
    if (!q) { results.replaceChildren(renderEmptyState("输入关键字开始搜索", "支持代码或名称，如 AAPL / 600519 / 00700。")); return; }
    results.replaceChildren(h("p", { class: "muted", role: "status", text: "搜索中…" }));
    try {
      const payload = await api.search(q, 30);
      const rows = payload.rows ?? [];
      if (!rows.length) { results.replaceChildren(renderEmptyState("无匹配标的", `未找到与「${q}」匹配的代码或名称。`)); return; }
      results.replaceChildren(h("div", { class: "table-wrap" }, h("table", { class: "data", "aria-label": "搜索结果" },
        h("thead", {}, h("tr", {}, ...["代码", "名称", "市场", "最新价", "涨跌幅", "更新"].map((label) => h("th", { scope: "col", text: label })))),
        h("tbody", {}, ...rows.map((row) => {
          const href = `#/stock/${row.market}/${encodeURIComponent(row.symbol)}`;
          return h("tr", { tabindex: "0", "data-key": `${row.market}:${row.symbol}`, onclick: () => navigate(href),
            onkeydown: (event) => { if (event.key === "Enter") navigate(href); } },
            h("td", { "data-label": "代码" }, h("a", { href }, ...highlightNodes(row.symbol, q))),
            h("td", { "data-label": "名称" }, ...highlightNodes(row.name ?? "—", q)),
            h("td", { "data-label": "市场" }, h("span", { class: "badge", text: marketLabel(row.market) })),
            h("td", { class: "num", "data-label": "最新价", text: formatPrice(row.close, priceDigits(row)) }),
            h("td", { class: `num ${trendClass(row.change_pct)}`, "data-label": "涨跌幅", text: `${trendArrow(row.change_pct)} ${formatPercent(row.change_pct)}` }),
            h("td", { class: "num", "data-label": "更新", "data-mobile": "hide", text: formatDate(row.as_of) }),
          );
        })),
      )));
    } catch (error) {
      results.replaceChildren(renderErrorBox(error.message, { title: "搜索失败", onRetry: run }));
    }
  };
  let timer = null;
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 250); });
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { clearTimeout(timer); run(); } });
  await run();
  input.focus?.();
}
