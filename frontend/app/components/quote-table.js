/** 行情总览表格：窗口化渲染 + 事件委托 + 可排序；数字列右对齐且小数位按 price_digits。 */
import { NULL_TEXT } from "../core/constants.js";
import { currencyOf, formatDate, formatPercent, formatPrice, formatSigned, formatVolume, marketLabel, priceDigits, trendArrow, trendClass } from "../core/format.js";
import { closestFrom, fragment, h } from "../core/dom.js";
import { computeWindow } from "../core/virtual-list.js";
import { measureSync } from "../core/perf.js";

export const COLUMNS = Object.freeze([
  { key: "symbol", label: "代码", align: "left", sortable: true },
  { key: "name", label: "名称", align: "left", sortable: true },
  { key: "market", label: "市场", align: "left", sortable: true },
  { key: "close", label: "最新价", align: "right", sortable: true, numeric: true },
  { key: "change", label: "涨跌额", align: "right", sortable: true, numeric: true, trend: true },
  { key: "change_pct", label: "涨跌幅", align: "right", sortable: true, numeric: true, trend: true },
  { key: "volume", label: "成交量", align: "right", sortable: true, numeric: true },
  { key: "turnover", label: "成交额", align: "right", sortable: true, numeric: true },
  { key: "industry", label: "行业", align: "left", sortable: true },
  { key: "as_of", label: "更新", align: "right", sortable: true },
]);

const SORT_ICONS = Object.freeze({ asc: "▲", desc: "▼", none: "⇅" });
const OVERSCAN = 8;

export function sortRows(rows, key, direction = "desc") {
  const factor = direction === "asc" ? 1 : -1;
  return rows.slice().sort((a, b) => {
    const av = a?.[key], bv = b?.[key];
    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;
    if (typeof av === "number" && typeof bv === "number") return (av - bv) * factor;
    return String(av).localeCompare(String(bv), "zh-CN") * factor;
  });
}

export function filterRows(rows, { market = "ALL", query = "" } = {}) {
  const q = String(query || "").trim().toUpperCase();
  return rows.filter((row) => {
    if (market !== "ALL" && row.market !== market) return false;
    if (!q) return true;
    return String(row.symbol ?? "").toUpperCase().includes(q) || String(row.name ?? "").toUpperCase().includes(q);
  });
}

/** 数据条比例：相对同列最大绝对值；无有效值返回 0。 */
export function barWidth(value, scale) {
  const num = Number(value);
  if (!Number.isFinite(num) || !(scale > 0)) return 0;
  return Math.min(100, (Math.abs(num) / scale) * 100);
}

/** 移动端卡片列表只保留主字段；次要字段在详情页可见（列优先级，不丢数据）。 */
const MOBILE_HIDDEN = new Set(["涨跌额", "成交量", "成交额", "行业", "更新"]);

function td(label, attrs = {}, ...children) {
  return h("td", { "data-label": label, ...(MOBILE_HIDDEN.has(label) ? { "data-mobile": "hide" } : {}), ...attrs }, ...children);
}

function maxAbs(rows, key) {
  let max = 0;
  for (const row of rows) {
    const value = Math.abs(Number(row?.[key]));
    if (Number.isFinite(value) && value > max) max = value;
  }
  return max;
}

function changeCell(row, key, label, scale, digits) {
  const value = row[key];
  const text = key === "change_pct" ? formatPercent(value, 2) : formatSigned(value, digits);
  return td(label, { class: `num ${trendClass(value)}` },
    h("span", { class: "num__text", text: `${trendArrow(value)} ${text}` }),
    h("span", { class: "databar", "aria-hidden": "true" }, h("i", { style: `width:${barWidth(value, scale).toFixed(1)}%` })),
  );
}

function spacerRow(height, position) {
  return h("tr", { class: "v-spacer", "aria-hidden": "true", "data-position": position },
    h("td", { colspan: String(COLUMNS.length), style: `height:${Math.round(height)}px` }));
}

/** 单行渲染：不含事件监听（事件统一由 tbody 委托），flash 为价格变动闪烁类。 */
export function renderQuoteRow(row, { scale = { change: 0, change_pct: 0 }, index = null, flash = null } = {}) {
  const digits = priceDigits(row);
  const href = "#/stock/" + row.market + "/" + encodeURIComponent(row.symbol);
  return h("tr", {
    tabindex: "0", "data-market": row.market, "data-symbol": row.symbol, "data-key": `${row.market}:${row.symbol}`,
    ...(index === null ? {} : { "data-index": String(index) }),
  },
    td("代码", {}, h("a", { href, text: row.symbol })),
    td("名称", { text: row.name ?? NULL_TEXT }),
    td("市场", {}, h("span", {
      class: "badge", title: `${marketLabel(row.market)} · ${currencyOf(row.market)} · 源 ${row.source ?? "未知"}`, text: marketLabel(row.market),
    })),
    td("最新价", { class: `num ${flash ?? ""}`.trim(), text: formatPrice(row.close, digits) }),
    changeCell(row, "change", "涨跌额", scale.change, digits),
    changeCell(row, "change_pct", "涨跌幅", scale.change_pct, 2),
    td("成交量", { class: "num", text: formatVolume(row.volume) }),
    td("成交额", { class: "num", text: formatVolume(row.turnover) }),
    td("行业", { text: row.industry ?? NULL_TEXT }),
    td("更新", { class: "num", text: formatDate(row.as_of) }),
  );
}

/**
 * @returns {HTMLElement} .table-wrap 节点，附带 setRows(next) / getState() / repaint()
 */
export function renderQuoteTable(rows, { onSelect, sort = null, onSortChange = null, virtual = true, deferPaint = false } = {}) {
  let data = rows ?? [];
  let scale = { change: maxAbs(data, "change"), change_pct: maxAbs(data, "change_pct") };
  const state = { key: sort?.key ?? "change_pct", direction: sort?.direction ?? "desc" };
  const seen = new Map();
  let sorted = [];
  let rowHeight = 0;
  let frame = 0;
  // 移动端为卡片列表（高度可变），不做窗口化，交给 content-visibility
  const useVirtual = virtual && !globalThis.matchMedia?.("(max-width: 768px)").matches;

  const tbody = h("tbody");
  const headCells = new Map();
  const icons = new Map();
  const table = h("table", { class: "data", role: "table", "aria-label": "行情总览" });
  const wrap = h("div", { class: "table-wrap" + (useVirtual ? " table-wrap--scroll" : "") }, table);

  const paintHead = () => {
    for (const [key, cell] of headCells) {
      const active = key === state.key;
      cell.setAttribute("aria-sort", active ? (state.direction === "asc" ? "ascending" : "descending") : "none");
      const icon = icons.get(key);
      if (icon) icon.textContent = active ? SORT_ICONS[state.direction] : SORT_ICONS.none;
    }
  };

  const flashOf = (row) => {
    const key = `${row.market}:${row.symbol}`;
    const previous = seen.get(key);
    const close = Number(row.close);
    let flash = null;
    if (previous !== undefined && Number.isFinite(previous) && Number.isFinite(close) && close !== previous) {
      flash = close > previous ? "flash-up" : "flash-down";
    }
    if (Number.isFinite(close)) seen.set(key, close);
    return flash;
  };

  // 首帧还没有行高：先量一行（一次强制布局），避免「先全量渲染再收缩」
  const measureRowHeight = () => {
    const probe = renderQuoteRow(sorted[0], { scale });
    tbody.replaceChildren(probe);
    rowHeight = probe.getBoundingClientRect?.().height ?? 0;
  };

  const renderWindow = () => {
    if (useVirtual && !rowHeight && sorted.length) measureRowHeight();
    const win = useVirtual
      ? computeWindow({ scrollTop: wrap.scrollTop ?? 0, viewportHeight: wrap.clientHeight ?? 0, rowHeight, count: sorted.length, overscan: OVERSCAN })
      : { start: 0, end: sorted.length, topPad: 0, bottomPad: 0, virtual: false };
    const nodes = [];
    if (win.topPad > 0) nodes.push(spacerRow(win.topPad, "top"));
    for (let index = win.start; index < win.end; index += 1) {
      nodes.push(renderQuoteRow(sorted[index], { scale, index, flash: flashOf(sorted[index]) }));
    }
    if (win.bottomPad > 0) nodes.push(spacerRow(win.bottomPad, "bottom"));
    // 批量插入：先在 DocumentFragment 组装，再一次性替换
    tbody.replaceChildren(fragment(...nodes));
    if (!rowHeight) rowHeight = tbody.querySelector("tr:not(.v-spacer)")?.getBoundingClientRect?.().height ?? 0;
    if (useVirtual) wrap.dataset.edge = win.virtual && win.bottomPad > 0 ? "bottom" : "none";
  };

  const paint = () => {
    sorted = sortRows(data, state.key, state.direction);
    paintHead();
    renderWindow();
  };

  const toggle = (key) => {
    if (state.key === key) state.direction = state.direction === "asc" ? "desc" : "asc";
    else { state.key = key; state.direction = COLUMNS.find((col) => col.key === key)?.numeric ? "desc" : "asc"; }
    measureSync("table:sort", paint);
    onSortChange?.({ ...state });
  };

  const rowOf = (event) => {
    const tr = closestFrom(event.target, "tr[data-key]");
    return tr ? sorted[Number(tr.getAttribute("data-index"))] : undefined;
  };
  // 事件委托：整表只有 tbody 上两个监听器，不逐行绑定
  tbody.addEventListener("click", (event) => { const row = rowOf(event); if (row) onSelect?.(row); });
  tbody.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    const row = rowOf(event);
    if (row) { event.preventDefault?.(); onSelect?.(row); }
  });
  wrap.addEventListener("scroll", () => {
    if (!useVirtual || frame) return;
    const raf = globalThis.requestAnimationFrame ?? ((fn) => setTimeout(fn, 16));
    frame = raf(() => { frame = 0; renderWindow(); });
  });

  const headerCells = COLUMNS.map((col) => {
    const icon = h("span", { class: "sort-icon", "aria-hidden": "true" });
    const cell = h("th", {
      scope: "col", style: "text-align:" + col.align, tabindex: col.sortable ? "0" : null,
      onclick: col.sortable ? () => toggle(col.key) : undefined,
      onkeydown: col.sortable ? (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault?.(); toggle(col.key); }
      } : undefined,
    }, h("span", { class: "th__label", text: col.label }), col.sortable ? icon : null);
    headCells.set(col.key, cell);
    icons.set(col.key, icon);
    return cell;
  });
  table.append(h("thead", {}, h("tr", {}, ...headerCells)), tbody);
  // 容器尺寸变化（如视口从移动端切回桌面）时重算窗口
  if (typeof globalThis.ResizeObserver === "function") new globalThis.ResizeObserver(() => renderWindow()).observe(wrap);
  // deferPaint：先挂到 DOM 再由调用方 repaint，首帧即可按真实视口高度窗口化
  if (!deferPaint) paint();

  wrap.setRows = (next) => {
    data = next ?? [];
    scale = { change: maxAbs(data, "change"), change_pct: maxAbs(data, "change_pct") };
    paint();
  };
  wrap.getState = () => ({ ...state });
  wrap.repaint = paint;
  return wrap;
}
