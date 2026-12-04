import assert from "node:assert/strict";
import test from "node:test";
import { installDom, createStorage } from "./dom-shim.mjs";

installDom();

const table = await import("../app/components/quote-table.js");
const badge = await import("../app/components/freshness-badge.js");
const header = await import("../app/components/app-header.js");
const searchBox = await import("../app/components/search-box.js");
const sparkline = await import("../app/components/sparkline.js");
const scoreBar = await import("../app/components/score-bar.js");
const groups = await import("../app/components/indicator-groups.js");
const strip = await import("../app/components/data-strip.js");
const states = await import("../app/components/states.js");
const { h } = await import("../app/core/dom.js");
const shortcuts = await import("../app/components/shortcuts.js");
const helpDialog = await import("../app/components/help-dialog.js");

const ROWS = [
  { market: "US", symbol: "AAPL", name: "Apple", close: 212, change: 2, change_pct: 1.5, volume: 1000, turnover: null, as_of: "2026-11-16" },
  { market: "A", symbol: "600519", name: "贵州茅台", close: 1457.7, change: -30, change_pct: -2.5, volume: 2000, turnover: 500, as_of: "2026-11-17" },
  { market: "HK", symbol: "00700", name: "腾讯控股", close: 393, change: 0, change_pct: 0.0, volume: 3000, turnover: 900, as_of: "2026-11-17" },
];

const cellOf = (row, label) => row.children.find((cell) => cell.getAttribute("data-label") === label);

test("filterRows: 市场与关键字过滤", () => {
  assert.equal(table.filterRows(ROWS, { market: "A" }).length, 1);
  assert.equal(table.filterRows(ROWS, { query: "腾讯" }).length, 1);
  assert.equal(table.filterRows(ROWS, { market: "ALL", query: "600" }).length, 1);
  assert.equal(table.filterRows(ROWS, { market: "US", query: "茅台" }).length, 0);
});

test("sortRows: 数值降序且 NULL 排在最后", () => {
  const sorted = table.sortRows(ROWS, "change_pct", "desc");
  assert.deepEqual(sorted.map((r) => r.symbol), ["AAPL", "00700", "600519"]);
  const byTurnover = table.sortRows(ROWS, "turnover", "desc");
  assert.equal(byTurnover[0].symbol, "00700");
  assert.equal(byTurnover[byTurnover.length - 1].symbol, "AAPL");
  const asc = table.sortRows(ROWS, "symbol", "asc");
  assert.deepEqual(asc.map((r) => r.symbol), ["00700", "600519", "AAPL"]);
});

test("renderQuoteTable: 表头齐全且默认按涨跌幅降序", () => {
  const node = table.renderQuoteTable(ROWS);
  const headers = node.findAll((n) => n.tagName === "TH").map((n) => n.find((c) => c.className === "th__label")?.textContent);
  assert.deepEqual(headers, ["代码", "名称", "市场", "最新价", "涨跌额", "涨跌幅", "成交量", "成交额", "行业", "更新"]);
  const firstRow = node.findAll((n) => n.tagName === "TR")[1];
  assert.equal(cellOf(firstRow, "代码").textContent, "AAPL");
  assert.equal(cellOf(firstRow, "更新").textContent, "2026-11-16");
  assert.equal(cellOf(firstRow, "更新").getAttribute("data-mobile"), "hide");
  assert.equal(cellOf(firstRow, "涨跌幅").getAttribute("data-mobile"), null);
});

test("renderQuoteTable: 点击表头切换排序并显示方向图标", () => {
  const node = table.renderQuoteTable(ROWS);
  const th = node.findAll((n) => n.tagName === "TH").find((n) => n.textContent.includes("涨跌幅"));
  assert.equal(th.getAttribute("aria-sort"), "descending");
  assert.equal(th.find((c) => c.className === "sort-icon").textContent, "▼");
  th.dispatch("click");
  const rows = node.findAll((n) => n.tagName === "TR").slice(1);
  assert.equal(cellOf(rows[0], "代码").textContent, "600519");
  assert.equal(th.getAttribute("aria-sort"), "ascending");
  assert.equal(th.find((c) => c.className === "sort-icon").textContent, "▲");
});

test("renderQuoteTable: 排序状态通过 onSortChange 回传", () => {
  const seen = [];
  const node = table.renderQuoteTable(ROWS, { onSortChange: (state) => seen.push(state) });
  const th = node.findAll((n) => n.tagName === "TH").find((n) => n.textContent.includes("最新价"));
  th.dispatch("keydown", { key: "Enter" });
  assert.deepEqual(seen, [{ key: "close", direction: "desc" }]);
});

test("renderQuoteTable: NULL 字段渲染占位符", () => {
  const node = table.renderQuoteTable([ROWS[0]]);
  const row = node.findAll((n) => n.tagName === "TR")[1];
  assert.equal(cellOf(row, "成交额").textContent, "—");
  assert.equal(cellOf(row, "行业").textContent, "—");
});

test("renderQuoteTable: 涨跌方向同时带符号与颜色类", () => {
  const node = table.renderQuoteTable(ROWS);
  const rows = node.findAll((n) => n.tagName === "TR").slice(1);
  const up = cellOf(rows.find((r) => r.getAttribute("data-symbol") === "AAPL"), "涨跌幅");
  const down = cellOf(rows.find((r) => r.getAttribute("data-symbol") === "600519"), "涨跌幅");
  const flat = cellOf(rows.find((r) => r.getAttribute("data-symbol") === "00700"), "涨跌幅");
  assert.ok(up.className.includes("up"));
  assert.ok(up.textContent.startsWith("▲ +1.50%"));
  assert.ok(down.className.includes("down"));
  assert.ok(down.textContent.startsWith("▼ -2.50%"));
  assert.ok(flat.className.includes("flat"));
  assert.ok(flat.textContent.startsWith("– 0.00%"));
});

test("barWidth: 数据条按同列最大绝对值归一，缺失为 0", () => {
  assert.equal(table.barWidth(5, 10), 50);
  assert.equal(table.barWidth(-5, 10), 50);
  assert.equal(table.barWidth(null, 10), 0);
  assert.equal(table.barWidth(5, 0), 0);
  const node = table.renderQuoteTable(ROWS);
  const rows = node.findAll((n) => n.tagName === "TR").slice(1);
  const aapl = cellOf(rows.find((r) => r.getAttribute("data-symbol") === "AAPL"), "涨跌幅");
  const maotai = cellOf(rows.find((r) => r.getAttribute("data-symbol") === "600519"), "涨跌幅");
  assert.equal(aapl.find((n) => n.tagName === "I").getAttribute("style"), "width:60.0%");
  assert.equal(maotai.find((n) => n.tagName === "I").getAttribute("style"), "width:100.0%");
});

test("renderQuoteTable: 行可用键盘与鼠标激活（tbody 事件委托，不逐行绑定）", () => {
  const picked = [];
  const node = table.renderQuoteTable(ROWS, { onSelect: (row) => picked.push(row.symbol) });
  const tbody = node.find((n) => n.tagName === "TBODY");
  const row = node.findAll((n) => n.tagName === "TR")[1];
  assert.equal(row.listeners.click, undefined);
  assert.equal(row.listeners.keydown, undefined);
  tbody.dispatch("keydown", { key: "Enter", target: row.children[0] });
  tbody.dispatch("keydown", { key: "Tab", target: row.children[0] });
  tbody.dispatch("click", { target: row.children[0].children[0] });
  tbody.dispatch("click", { target: tbody });
  assert.deepEqual(picked, ["AAPL", "AAPL"]);
});

test("renderQuoteTable: setRows 换数据并对价格变动加闪烁类", () => {
  const node = table.renderQuoteTable([ROWS[0]]);
  assert.equal(node.findAll((n) => n.tagName === "TR").length, 2);
  node.setRows([{ ...ROWS[0], close: 215 }]);
  assert.ok(cellOf(node.findAll((n) => n.tagName === "TR")[1], "最新价").className.includes("flash-up"));
  node.setRows([{ ...ROWS[0], close: 215 }]);
  assert.ok(!cellOf(node.findAll((n) => n.tagName === "TR")[1], "最新价").className.includes("flash"));
  node.setRows([{ ...ROWS[0], close: 210 }]);
  assert.ok(cellOf(node.findAll((n) => n.tagName === "TR")[1], "最新价").className.includes("flash-down"));
  node.setRows([]);
  assert.equal(node.findAll((n) => n.tagName === "TR").length, 1);
});

test("renderQuoteTable: deferPaint 延后首帧，挂载后 repaint 才渲染", () => {
  const node = table.renderQuoteTable(ROWS, { deferPaint: true });
  assert.equal(node.findAll((n) => n.tagName === "TR").length, 1);
  node.repaint();
  assert.equal(node.findAll((n) => n.tagName === "TR").length, 4);
});

test("renderQuoteTable: 有布局信息时只渲染可见窗口并用占位行补齐", async () => {
  const many = Array.from({ length: 200 }, (_, i) => ({
    market: "US", symbol: `S${i}`, name: `名称${i}`, close: 100 + i, change: 1, change_pct: i / 10, volume: 1, turnover: 1, as_of: "2026-11-16",
  }));
  const node = table.renderQuoteTable(many);
  node.clientHeight = 400;
  node.scrollTop = 0;
  node.repaint();
  const dataRows = () => node.findAll((n) => n.tagName === "TR" && n.getAttribute("data-index") !== null);
  assert.equal(dataRows().length, 18);
  const bottom = node.find((n) => n.className === "v-spacer");
  assert.equal(bottom.getAttribute("data-position"), "bottom");
  assert.equal(bottom.children[0].getAttribute("style"), "height:8008px");
  assert.equal(node.dataset.edge, "bottom");
  node.scrollTop = 4400;
  node.dispatch("scroll");
  await new Promise((resolve) => setTimeout(resolve, 40));
  const top = node.find((n) => n.className === "v-spacer" && n.getAttribute("data-position") === "top");
  assert.equal(top.children[0].getAttribute("style"), "height:4048px");
  assert.equal(dataRows()[0].getAttribute("data-index"), "92");
  node.scrollTop = 8400;
  node.dispatch("scroll");
  await new Promise((resolve) => setTimeout(resolve, 40));
  assert.equal(dataRows().at(-1).getAttribute("data-index"), "199");
  assert.equal(node.find((n) => n.className === "v-spacer" && n.getAttribute("data-position") === "bottom"), null);
  assert.equal(node.dataset.edge, "none");
});

test("freshnessState: 最新/滞后/缺失三种态", () => {
  assert.equal(badge.freshnessState({ as_of: "2026-11-17", expected_trading_day: "2026-11-17" }).tone, "fresh");
  assert.equal(badge.freshnessState({ as_of: "2026-11-14", expected_trading_day: "2026-11-17" }).tone, "stale");
  assert.equal(badge.freshnessState(null).tone, "stale");
  assert.equal(badge.freshnessState(null).text, "无数据");
});

test("renderFreshnessBadge: 逐市场展示并标注数据源", () => {
  const node = badge.renderFreshnessBadge({
    generated_at: "2026-11-17T16:00:00Z",
    markets: { A: { as_of: "2026-11-17", expected_trading_day: "2026-11-17", source: "eastmoney" }, US: { as_of: "2026-11-16", expected_trading_day: "2026-11-16", source: "yahoo" } },
  });
  const text = node.textContent;
  assert.ok(text.includes("A 股"));
  assert.ok(text.includes("美股"));
  assert.ok(text.includes("2026-11-17"));
});

test("renderDataStrip: 来源/口径/截止集中一处，缺口与说明可见", () => {
  const node = strip.renderDataStrip({
    schema_version: 1, as_of: "2026-11-17", generated_at: "2026-11-17T16:49:10+00:00", universe_count: 200,
    markets: { US: { as_of: "2026-11-16", expected_trading_day: "2026-11-17", source: "yahoo", rows: 166, timezone: "America/New_York", missing_fields: ["turnover"] } },
    sources: [{ id: "yahoo", name: "Yahoo Finance Chart API", fields: ["open", "close"], license: "公开接口" }],
    notes: ["财务数据未接入"],
  }, { source: "yahoo", adjust: "provider adjusted close", asOf: "2026-11-16" });
  const text = node.textContent;
  assert.ok(text.includes("美股"));
  assert.ok(text.includes("缺 1 项"));
  assert.ok(text.includes("源 yahoo"));
  assert.ok(text.includes("口径 provider adjusted close"));
  assert.ok(text.includes("截止 2026-11-16"));
  assert.ok(text.includes("标的 200"));
  assert.ok(text.includes("Yahoo Finance Chart API"));
  assert.ok(text.includes("财务数据未接入"));
  assert.ok(strip.renderDataStrip(null).textContent.includes("快照元数据不可用"));
  assert.equal(strip.marketMetaOf({ markets: { a: { rows: 1 } } }, "A").rows, 1);
});

test("renderSparkline: 有数据输出 path，数据不足显式占位", () => {
  const ok = sparkline.renderSparkline([1, 2, 3], { label: "近 5 日走势" });
  assert.ok(ok.innerHTML.includes('<path d="M'));
  assert.ok(ok.innerHTML.includes('vector-effect="non-scaling-stroke"'));
  assert.equal(ok.getAttribute("aria-label"), "近 5 日走势");
  const empty = sparkline.renderSparkline([1], { label: "近 5 日走势" });
  assert.equal(empty.textContent, "—");
  assert.equal(empty.className, "spark spark--empty");
});

test("renderScoreBar: 6 段刻度 + 游标 + meter 语义", () => {
  const bar = scoreBar.renderScoreBar(66.67);
  assert.equal(bar.getAttribute("role"), "meter");
  assert.equal(bar.getAttribute("aria-valuenow"), "66.67");
  const segs = bar.findAll((n) => String(n.className).startsWith("score-bar__seg"));
  assert.equal(segs.length, 6);
  assert.equal(segs.filter((n) => n.className.includes("score-bar__seg--on")).length, 4);
  assert.equal(scoreBar.renderScoreBar(null).findAll((n) => n.className.includes("score-bar__seg--on")).length, 0);
  assert.equal(bar.find((n) => n.className === "score-bar__cursor").getAttribute("style"), "left:66.67%");
  assert.deepEqual(bar.findAll((n) => n.tagName === "SPAN" && n.parentNode?.className === "score-bar__ticks").map((n) => n.textContent), ["0", "17", "33", "50", "67", "83", "100"]);
  assert.equal(scoreBar.scoreFill(null), null);
  assert.equal(scoreBar.renderScoreBar(null).getAttribute("aria-valuenow"), null);
});

test("groupPassRate: 只统计布尔检查，数值分组不伪造判定", () => {
  const flags = [{ label: "站上 SMA20", value: "是" }, { label: "站上 SMA50", value: "否" }, { label: "收盘", value: "212.00" }];
  assert.deepEqual(groups.groupPassRate(flags), { passed: 1, total: 2, pct: 50 });
  assert.equal(groups.groupPassRate([{ label: "20 日动量", value: "+3.20%" }]), null);
  assert.ok(groups.renderPassRate(null).textContent.includes("通过率 —"));
  assert.equal(groups.renderPassRate({ passed: 2, total: 2, pct: 100 }).textContent, "通过率 2/2");
});

test("renderIndicatorSection: 评分条、分组通过率与缺失清单", () => {
  const section = groups.renderIndicatorSection({
    bar_count: 250, last_bar: "2026-11-16", warmup_ok: true, source: "yahoo", trend_score: 66.67, missing: ["atr_14"],
    groups: [
      { title: "趋势结构", items: [{ label: "站上 SMA20", value: "是", cls: "up" }, { label: "站上 SMA50", value: "否", cls: "down" }] },
      { title: "动量", items: [{ label: "20 日动量", value: "+3.20%", cls: "up" }] },
    ],
  });
  const text = section.textContent;
  assert.ok(text.includes("66.67 / 100"));
  assert.ok(text.includes("通过率 1/2"));
  assert.ok(text.includes("通过率 —"));
  assert.ok(text.includes("样本 250 根"));
  assert.ok(text.includes("atr_14"));
  assert.equal(section.find((n) => n.getAttribute("role") === "meter").getAttribute("aria-valuenow"), "66.67");
});

test("states: 加载/空/异常三态互不复用", () => {
  let retried = 0;
  const error = states.renderErrorBox("请求失败（HTTP 500）", { onRetry: () => { retried += 1; } });
  assert.equal(error.getAttribute("role"), "alert");
  assert.ok(error.textContent.includes("HTTP 500"));
  error.find((n) => n.tagName === "BUTTON").dispatch("click");
  assert.equal(retried, 1);
  const empty = states.renderEmptyState("无匹配标的", "换个关键字");
  assert.equal(empty.getAttribute("role"), "status");
  assert.ok(empty.textContent.includes("换个关键字"));
  const skeleton = states.renderSkeletonTable(3, 4);
  assert.equal(skeleton.findAll((n) => n.tagName === "TR").length, 3);
  assert.equal(states.renderSkeletonCards(2).length, 2);
});

test("renderHeader: 导航项与 aria-current", () => {
  const node = header.renderHeader({ current: "#/watchlist", theme: "dark", onToggleTheme: () => {} });
  const links = node.findAll((n) => n.tagName === "A").map((n) => ({ href: n.getAttribute("href"), current: n.getAttribute("aria-current") }));
  assert.equal(links.length, 3);
  assert.equal(links[1].href, "#/watchlist");
  assert.equal(links[1].current, "page");
  assert.equal(links[0].current, null);
});

test("applyTheme: 写入 dataset 并持久化到版本化键，非法值回落 dark", () => {
  const storage = createStorage();
  assert.equal(header.applyTheme("light", storage), "light");
  assert.equal(globalThis.document.documentElement.dataset.theme, "light");
  assert.equal(storage.getItem("行情终端:v2:app:theme"), '"light"');
  assert.equal(header.applyTheme("neon", storage), "dark");
  assert.equal(header.readTheme(storage), "dark");
  assert.equal(header.readTheme(createStorage()), "dark");
  assert.equal(header.readTheme(createStorage({ "inv.theme.v1": "light" })), "light");
  assert.equal(header.readTheme(createStorage({ "行情终端:v2:app:theme": '"light"' })), "light");
  assert.equal(header.readTheme(createStorage({ "行情终端:v2:app:theme": "{bad" })), "dark");
});

test("installShortcuts: / 聚焦搜索、j/k 移动行、? 帮助、Esc 关闭、输入框内不触发", () => {
  const listeners = {};
  const win = { addEventListener: (type, fn) => { listeners[type] = fn; }, removeEventListener: () => {} };
  let focused = 0;
  let helped = 0;
  let escaped = 0;
  const input = { tagName: "INPUT", focus: () => { focused += 1; } };
  const rowA = h("tr", { "data-key": "US:AAPL", "data-index": "0", tabindex: "0" });
  const rowB = h("tr", { "data-key": "A:600519", "data-index": "1", tabindex: "0" });
  const table = h("table", { class: "data" }, h("tbody", {}, rowA, rowB));
  const root = { querySelector: (selector) => (selector.includes("input") ? input : selector.includes("table") ? table : null) };
  const off = shortcuts.installShortcuts({ root, win, onHelp: () => { helped += 1; }, onEscape: () => { escaped += 1; } });
  listeners.keydown({ key: "/", target: { tagName: "BODY" } });
  assert.equal(focused, 1);
  listeners.keydown({ key: "/", target: input });
  assert.equal(focused, 1);
  listeners.keydown({ key: "?", target: { tagName: "BODY" } });
  assert.equal(helped, 1);
  listeners.keydown({ key: "?", target: input });
  assert.equal(helped, 1);
  listeners.keydown({ key: "Escape", target: input });
  assert.equal(escaped, 1);
  globalThis.document.activeElement = null;
  assert.equal(shortcuts.moveRowFocus(table, 1, { schedule: () => {} }), rowA);
  assert.equal(globalThis.document.activeElement, rowA);
  assert.equal(shortcuts.moveRowFocus(table, 1, { schedule: () => {} }), rowB);
  assert.equal(shortcuts.moveRowFocus(table, -1, { schedule: () => {} }), rowA);
  assert.equal(shortcuts.moveRowFocus(table, 1, { schedule: () => {} }), rowB);
  // 目标行不在渲染窗口内：返回 null 并交给滚动重绘后再聚焦
  assert.equal(shortcuts.moveRowFocus(table, 1, { schedule: () => {} }), null);
  listeners.keydown({ key: "j", target: { tagName: "BODY" } });
  listeners.keydown({ key: "k", target: input });
  assert.equal(shortcuts.isTypingTarget(input), true);
  assert.equal(shortcuts.isTypingTarget({ tagName: "DIV" }), false);
  off();
});

test("renderHelpDialog: 打开/关闭切换、遮罩关闭、焦点落到关闭按钮", () => {
  let closed = 0;
  const help = helpDialog.renderHelpDialog({ onClose: () => { closed += 1; } });
  assert.equal(help.isOpen(), false);
  help.open();
  assert.equal(help.isOpen(), true);
  const closeButton = help.element.children[0].children[2];
  assert.equal(globalThis.document.activeElement, closeButton);
  closeButton.dispatch("click");
  assert.equal(help.isOpen(), false);
  assert.equal(closed, 1);
  help.element.dispatch("click", { target: help.element });
  assert.equal(closed, 2);
  assert.ok(help.element.textContent.includes("聚焦搜索框"));
  assert.equal(help.element.children[0].getAttribute("role"), "dialog");
});

test("renderSearchBox: 键盘上下选择与回车回调", async () => {
  const picked = [];
  const box = searchBox.renderSearchBox({ onQuery: async () => ROWS, onSelect: (row) => picked.push(row.symbol), debounceMs: 0 });
  box.setResults(ROWS);
  box.input.dispatch("keydown", { key: "ArrowDown" });
  box.input.dispatch("keydown", { key: "Enter" });
  assert.deepEqual(picked, ["600519"]);
  box.input.dispatch("keydown", { key: "Escape" });
});

test("renderSearchBox: 命中片段高亮并展示市场与最近价", () => {
  const box = searchBox.renderSearchBox({ onQuery: async () => ROWS, onSelect: () => {} });
  box.input.value = "AAPL";
  box.setResults([ROWS[0]]);
  assert.deepEqual(box.root.findAll((n) => n.tagName === "MARK").map((n) => n.textContent), ["AAPL"]);
  assert.ok(box.root.textContent.includes("美股"));
  assert.ok(box.root.textContent.includes("212.00"));
  assert.equal(box.input.getAttribute("aria-expanded"), "true");
});
test("样式令牌：页面与组件内不写死色值（C3）", async () => {
  const { readdirSync, readFileSync } = await import("node:fs");
  const offenders = [];
  for (const dir of ["../app/pages", "../app/components"]) {
    for (const name of readdirSync(new URL(dir + "/", import.meta.url))) {
      if (!name.endsWith(".js")) continue;
      const text = readFileSync(new URL(`${dir}/${name}`, import.meta.url), "utf8");
      const hit = text.match(/#[0-9a-fA-F]{3,6}\b|rgba\(/);
      if (hit) offenders.push(`${dir}/${name}: ${hit[0]}`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("样式令牌：语义色与 soft 变体在两套主题中同时定义", async () => {
  const { readFileSync } = await import("node:fs");
  const css = readFileSync(new URL("../app/styles/tokens.css", import.meta.url), "utf8");
  const dark = css.slice(css.indexOf(':root[data-theme="dark"]'), css.indexOf(':root[data-theme="light"]'));
  const light = css.slice(css.indexOf(':root[data-theme="light"]'));
  for (const token of ["--bg-canvas", "--bg-surface", "--bg-raised", "--bg-hover", "--up", "--down", "--flat", "--warn", "--accent", "--up-soft", "--down-soft", "--flat-soft", "--warn-soft", "--accent-soft"]) {
    assert.ok(dark.includes(token + ":"), `dark 缺少 ${token}`);
    assert.ok(light.includes(token + ":"), `light 缺少 ${token}`);
  }
});
