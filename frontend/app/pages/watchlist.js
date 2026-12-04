/** 页面：自选股。L1 概览与批量操作 → L2 行情表（分组/排序/相对强弱）→ L3 下钻到详情或 K 线。 */
import { MARKET_ORDER, QUOTE_LIMIT } from "../core/constants.js";
import { api } from "../core/http.js";
import { formatPercent, formatPoints, formatPrice, marketLabel, priceDigits, relativeStrength, trendArrow, trendClass } from "../core/format.js";
import { h } from "../core/dom.js";
import { replaceQuery } from "../core/router.js";
import { pickBenchmark } from "../core/benchmark.js";
import { groupNames, listKey, moveItem, removeFromWatchlist, removeMany, setGroup, writeWatchlist } from "../core/watchlist.js";
import { renderEmptyState, renderErrorBox, renderSkeletonTable } from "../components/states.js";

export async function renderWatchlist(mount, { watchlist, setWatchlist, query = {} }) {
  const page = h("div", { class: "page page--watchlist" });
  mount.replaceChildren(page);
  let list = watchlist ?? [];
  const commit = (next) => {
    list = next;
    writeWatchlist(globalThis.localStorage, next);
    setWatchlist?.(next);
  };
  const body = h("div");
  const heading = h("h1", { text: `自选股（${list.length}）` });
  page.append(h("section", { class: "card" },
    h("div", { class: "card__title" }, heading, h("a", { class: "btn btn--ghost", href: "#/overview", text: "去总览添加" })),
    body,
  ));

  if (!list.length) {
    body.append(renderEmptyState("尚未添加自选股", "在个股详情页点击「加自选」即可加入。"));
    return;
  }
  body.append(renderSkeletonTable(3, 6));
  try {
    const payload = await api.quotes({ symbols: list.map(listKey).join(","), limit: QUOTE_LIMIT });
    const rowsByKey = new Map((payload.rows ?? []).map((row) => [`${row.market}:${row.symbol}`, row]));
    const benchmarks = Object.fromEntries(MARKET_ORDER.map((market) => [market, pickBenchmark(payload.indices, market)]));
    const selected = new Set();
    const wantedGroup = typeof query.group === "string" ? query.group : "ALL";
    let groupFilter = groupNames(list).includes(wantedGroup) ? wantedGroup : "ALL";
    let dragFrom = null;

    const toolbar = h("div", { class: "toolbar" });
    const tableHost = h("div");
    body.replaceChildren(toolbar, tableHost);

    const paint = () => {
      heading.textContent = `自选股（${list.length}）`;
      if (!list.length) {
        body.replaceChildren(renderEmptyState("尚未添加自选股", "在个股详情页点击「加自选」即可加入。"));
        return;
      }
      const groups = groupNames(list);
      const visible = list
        .map((entry, index) => ({ entry, index, row: rowsByKey.get(listKey(entry)) ?? null }))
        .filter(({ entry }) => groupFilter === "ALL" || entry.group === groupFilter);
      const groupSelect = h("select", { class: "input", "aria-label": "按分组筛选", onchange: (event) => {
        groupFilter = event.target.value;
        replaceQuery({ group: groupFilter === "ALL" ? undefined : groupFilter });
        paint();
      } },
        h("option", { value: "ALL", text: "全部分组" }),
        ...groups.map((name) => h("option", { value: name, text: name })));
      groupSelect.value = groupFilter;
      const allChecked = visible.length > 0 && visible.every(({ entry }) => selected.has(listKey(entry)));
      toolbar.replaceChildren(
        groupSelect,
        h("label", { class: "check" },
          h("input", { type: "checkbox", "aria-label": "全选当前列表", ...(allChecked ? { checked: "checked" } : {}),
            onchange: (event) => {
              for (const { entry } of visible) {
                if (event.target.checked) selected.add(listKey(entry)); else selected.delete(listKey(entry));
              }
              paint();
            } }),
          h("span", { text: "全选" }),
        ),
        h("button", {
          class: "btn btn--ghost", type: "button", text: `删除所选（${selected.size}）`, disabled: selected.size ? null : "disabled",
          onclick: () => { commit(removeMany(list, [...selected])); selected.clear(); paint(); },
        }),
        h("span", { class: "muted", text: groupFilter === "ALL" ? "可拖拽行排序，或用 ↑ ↓ 按钮" : "筛选分组时不可拖拽排序" }),
      );

      if (!visible.length) {
        tableHost.replaceChildren(renderEmptyState("该分组暂无标的", "切换分组，或在详情页把标的加入该分组。"));
        return;
      }
      const tbody = h("tbody");
      for (const { entry, index, row } of visible) {
        const key = listKey(entry);
        const benchmark = benchmarks[entry.market];
        const rs = row ? relativeStrength(row.change_pct, benchmark?.change_pct) : null;
        const digits = priceDigits(row);
        tbody.append(h("tr", {
          draggable: groupFilter === "ALL" ? "true" : null, "data-index": String(index), "data-key": key,
        },
          h("td", { "data-label": "选择" }, h("input", {
            type: "checkbox", "aria-label": `选择 ${entry.symbol}`, ...(selected.has(key) ? { checked: "checked" } : {}),
            onchange: (event) => { if (event.target.checked) selected.add(key); else selected.delete(key); paint(); },
          })),
          h("td", { "data-label": "代码" }, h("a", { href: `#/stock/${entry.market}/${encodeURIComponent(entry.symbol)}`, text: entry.symbol })),
          h("td", { "data-label": "名称", text: entry.name ?? row?.name ?? "—" }),
          h("td", { "data-label": "市场", "data-mobile": "hide" }, h("span", { class: "badge", text: marketLabel(entry.market) })),
          h("td", { class: "num", "data-label": "最新价", text: row ? formatPrice(row.close, digits) : "—" }),
          h("td", { class: `num ${trendClass(row?.change_pct)}`, "data-label": "涨跌幅", text: row ? `${trendArrow(row.change_pct)} ${formatPercent(row.change_pct)}` : "—" }),
          h("td", {
            class: `num ${trendClass(rs)}`, "data-label": "相对强弱",
            title: benchmark ? `基准 ${benchmark.name ?? benchmark.symbol} ${formatPercent(benchmark.change_pct)}（同日涨跌幅之差）` : "该市场快照无指数，无法计算相对强弱",
            text: row ? `${trendArrow(rs)} ${formatPoints(rs)}` : "—",
          }),
          h("td", { "data-label": "分组" }, h("input", {
            class: "input", list: "watchlist-groups", value: entry.group, "aria-label": `${entry.symbol} 分组`,
            onchange: (event) => { commit(setGroup(list, entry.market, entry.symbol, event.target.value)); paint(); },
          })),
          h("td", { "data-label": "排序" },
            h("button", { class: "btn btn--ghost", type: "button", text: "↑", "aria-label": `上移 ${entry.symbol}`, onclick: () => { commit(moveItem(list, index, index - 1)); paint(); } }),
            h("button", { class: "btn btn--ghost", type: "button", text: "↓", "aria-label": `下移 ${entry.symbol}`, onclick: () => { commit(moveItem(list, index, index + 1)); paint(); } }),
          ),
          h("td", { "data-label": "操作" }, h("button", {
            class: "btn btn--ghost", type: "button", text: "移除",
            onclick: () => { commit(removeFromWatchlist(list, entry.market, entry.symbol)); selected.delete(key); paint(); },
          })),
        ));
      }
      tbody.addEventListener("dragstart", (event) => {
        dragFrom = Number(event.target.closest?.("tr")?.getAttribute("data-index"));
      });
      tbody.addEventListener("dragover", (event) => event.preventDefault());
      tbody.addEventListener("drop", (event) => {
        event.preventDefault();
        const to = Number(event.target.closest?.("tr")?.getAttribute("data-index"));
        if (Number.isInteger(dragFrom) && Number.isInteger(to)) { commit(moveItem(list, dragFrom, to)); paint(); }
        dragFrom = null;
      });
      const benchTitle = MARKET_ORDER.map((market) => {
        const benchmark = benchmarks[market];
        return benchmark ? `${marketLabel(market)}：${benchmark.name ?? benchmark.symbol} ${formatPercent(benchmark.change_pct)}` : `${marketLabel(market)}：无基准`;
      }).join("；");
      tableHost.replaceChildren(h("div", { class: "table-wrap" },
        h("table", { class: "data", "aria-label": "自选股行情" },
          h("thead", {}, h("tr", {},
            ...["选择", "代码", "名称", "市场", "最新价", "涨跌幅", "相对强弱", "分组", "排序", "操作"].map((label) =>
              h("th", { scope: "col", title: label === "相对强弱" ? `同日涨跌幅 − 基准涨跌幅。${benchTitle}` : null, text: label })),
          )),
          tbody,
        ),
        h("datalist", { id: "watchlist-groups" }, ...groups.map((name) => h("option", { value: name }))),
      ));
    };
    paint();
  } catch (error) {
    body.replaceChildren(renderErrorBox(error.message, { title: "自选股行情加载失败" }));
  }
}
