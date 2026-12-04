import assert from "node:assert/strict";
import test, { beforeEach } from "node:test";
import { installDom, createStorage } from "./dom-shim.mjs";

installDom();

const overview = await import("../app/pages/overview.js");
const detail = await import("../app/pages/detail.js");
const kline = await import("../app/pages/kline.js");
const watchlistPage = await import("../app/pages/watchlist.js");
const searchPage = await import("../app/pages/search.js");
const { h } = await import("../app/core/dom.js");

const META = {
  schema_version: 1,
  as_of: "2026-11-17",
  generated_at: "2026-11-17T16:49:10+00:00",
  universe_count: 200,
  markets: {
    A: { as_of: "2026-11-17", expected_trading_day: "2026-11-17", source: "eastmoney", rows: 23, timezone: "Asia/Shanghai", missing_fields: [] },
    US: { as_of: "2026-11-16", expected_trading_day: "2026-11-16", source: "yahoo", rows: 166, timezone: "America/New_York", missing_fields: ["turnover"] },
  },
  sources: [{ id: "yahoo", name: "Yahoo Finance Chart API", fields: ["open", "close"], license: "公开接口" }],
  notes: ["财务数据未接入"],
};
const ROWS = [
  { market: "US", symbol: "AAPL", name: "Apple Inc.", close: 212, change: 1.1, change_pct: 0.52, volume: 1000, turnover: null, as_of: "2026-11-16" },
  { market: "A", symbol: "600519", name: "贵州茅台", close: 1457.7, change: 3.8, change_pct: 0.26, volume: 2000, turnover: 500, as_of: "2026-11-17" },
];
const INDEX = { market: "A", symbol: "SH000001", name: "上证指数", close: 3584.58, change: -17.99, change_pct: -0.5, high: 3604.98, low: 3565.59, prev_close: 3602.57, turnover: null, as_of: "2026-11-17" };
const BARS = Array.from({ length: 60 }, (_, i) => ({
  date: `2026-10-${String((i % 28) + 1).padStart(2, "0")}`,
  open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 1000 + i,
}));
const QUOTE_DETAIL = {
  quote: { market: "US", symbol: "AAPL", name: "Apple Inc.", close: 212, change: 1.1, change_pct: 0.52, open: 210, high: 213, low: 209, prev_close: 210.9, volume: 1000, turnover: null, currency: "USD", price_digits: 2, industry: null, as_of: "2026-11-16", source: "yahoo" },
  stats: [{ label: "今开", value: "210.00" }, { label: "最高", value: "213.00" }, { label: "成交额", value: "—" }],
  recent_closes: [200, 205, 210],
  source: "yahoo",
  data_gaps: ["以下字段数据源未提供：turnover"],
};
const INDICATORS = {
  market: "US", symbol: "AAPL", as_of: "2026-11-16", last_bar: "2026-11-16", bar_count: 250, source: "yahoo",
  trend_score: 66.67, warmup_ok: true, missing: ["atr_14"],
  groups: [
    { title: "趋势结构", items: [{ label: "站上 SMA20", value: "是", cls: "up" }, { label: "站上 SMA50", value: "否", cls: "down" }, { label: "收盘", value: "212.00" }] },
    { title: "动量", items: [{ label: "20 日动量", value: "+3.20%", cls: "up" }] },
  ],
};

function stubFetch(routes) {
  globalThis.fetch = async (url) => {
    const path = String(url).split("?")[0];
    for (const [prefix, payload] of Object.entries(routes)) {
      if (path.startsWith(prefix)) {
        return { ok: true, status: 200, json: async () => (typeof payload === "function" ? payload(url) : payload) };
      }
    }
    return { ok: false, status: 404, json: async () => ({ detail: "not found" }) };
  };
}

function fakeECharts() {
  const handlers = {};
  globalThis.echarts = {
    init: () => ({ setOption: () => {}, on: (type, fn) => { handlers[type] = fn; }, resize: () => {}, dispose: () => {} }),
  };
  return handlers;
}

/** 记录 replaceState 调用：页面把视图状态同步到 hash query 时使用。 */
function installHistory() {
  const calls = [];
  globalThis.history = { replaceState: (_state, _title, url) => { calls.push(url); globalThis.location.hash = url; } };
  return calls;
}

beforeEach(() => {
  globalThis.localStorage = createStorage();
  installHistory();
  globalThis.location.hash = "#/overview";
});

test("overview 页面：指数卡片含振幅/成交额/迷你走势 + 行情表 + 数据条", async () => {
  stubFetch({
    "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [INDEX] },
    "/api/kline": { market: "A", symbol: "SH000001", bars: [{ date: "2026-11-13", close: 3600 }, { date: "2026-11-16", close: 3590 }, { date: "2026-11-17", close: 3584.58 }] },
  });
  const mount = h("div");
  await overview.renderOverview(mount, { meta: META, navigate: () => {} });
  const text = mount.textContent;
  assert.ok(text.includes("行情总览"));
  assert.ok(text.includes("上证指数"));
  assert.ok(text.includes("振幅"));
  assert.ok(text.includes("1.09%"));
  assert.ok(text.includes("成交额"));
  assert.ok(text.includes("Apple Inc."));
  assert.ok(text.includes("A 股"));
  assert.ok(text.includes("共 2 条"));
  assert.ok(text.includes("财务数据未接入"));
  const spark = mount.find((n) => n.tagName === "SPAN" && String(n.className).includes("spark--down"));
  assert.ok(spark && spark.innerHTML.includes("<path"));
  assert.equal(mount.find((n) => n.className === "data-strip").getAttribute("role"), "group");
});

test("overview 页面：指数走势接口失败时显式标注而非静默留空", async () => {
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [INDEX] } });
  const mount = h("div");
  await overview.renderOverview(mount, { meta: META, navigate: () => {} });
  assert.ok(mount.textContent.includes("走势不可用"));
  assert.ok(mount.textContent.includes("HTTP 404"));
});

test("overview 页面：接口失败时给出可读错误而不是空白", async () => {
  stubFetch({});
  const mount = h("div");
  await overview.renderOverview(mount, { meta: META, navigate: () => {} });
  assert.ok(mount.textContent.includes("行情加载失败"));
  assert.ok(mount.textContent.includes("指数加载失败"));
});

test("overview 页面：市场筛选按钮切换过滤结果", async () => {
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [] } });
  const mount = h("div");
  let navigated = null;
  await overview.renderOverview(mount, { meta: META, navigate: (hash) => { navigated = hash; } });
  const aShareButton = mount.findAll((n) => n.tagName === "BUTTON").find((b) => b.textContent === "A 股");
  assert.ok(aShareButton);
  aShareButton.dispatch("click");
  assert.equal(aShareButton.getAttribute("aria-pressed"), "true");
  assert.ok(mount.textContent.includes("共 1 条"));
  const row = mount.findAll((n) => n.tagName === "TR")[1];
  mount.find((n) => n.tagName === "TBODY").dispatch("click", { target: row.children[0] });
  assert.ok(navigated && navigated.startsWith("#/stock/A/"));
});

test("overview 页面：筛选后无标的时显示空态", async () => {
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 1, rows: [ROWS[0]], indices: [] } });
  const mount = h("div");
  await overview.renderOverview(mount, { meta: META, navigate: () => {} });
  mount.findAll((n) => n.tagName === "BUTTON").find((b) => b.textContent === "港股").dispatch("click");
  assert.ok(mount.textContent.includes("该市场暂无标的"));
});

test("detail 页面：报价头 + 指标分组通过率 + 评分条 + 52 周位置 + 数据缺口 + 加自选", async () => {
  stubFetch({
    "/api/quotes/US/AAPL": QUOTE_DETAIL,
    "/api/indicators/US/AAPL": INDICATORS,
    "/api/kline/US/AAPL": { market: "US", symbol: "AAPL", adjust: "provider adjusted close", source: "yahoo", as_of: "2026-11-16", bars: BARS },
  });
  const mount = h("div");
  let stored = [];
  await detail.renderDetail(mount, {
    params: { market: "US", symbol: "AAPL" }, meta: META,
    watchlist: [], setWatchlist: (next) => { stored = next; },
  });
  const text = mount.textContent;
  assert.ok(text.includes("Apple Inc."));
  assert.ok(text.includes("关键指标"));
  assert.ok(text.includes("数据缺口"));
  assert.ok(text.includes("66.67 / 100"));
  assert.ok(text.includes("通过率 1/2"));
  assert.ok(text.includes("通过率 —"));
  assert.ok(text.includes("52 周位置"));
  assert.ok(text.includes("99.2%"));
  assert.ok(text.includes("provider adjusted close"));
  assert.ok(text.includes("精度 2 位"));
  assert.equal(mount.find((n) => n.getAttribute("role") === "meter" && n.getAttribute("aria-label") === "趋势评分").getAttribute("aria-valuenow"), "66.67");
  const watchBtn = mount.findAll((n) => n.tagName === "BUTTON").find((n) => n.textContent.includes("加自选"));
  assert.ok(watchBtn, "详情页必须有加自选按钮");
  watchBtn.dispatch("click");
  assert.equal(stored.length, 1);
  assert.equal(watchBtn.getAttribute("aria-pressed"), "true");
});

test("detail 页面：标的不存在时展示错误区块", async () => {
  stubFetch({});
  const mount = h("div");
  await detail.renderDetail(mount, { params: { market: "US", symbol: "NOPE" }, meta: META, watchlist: [], setWatchlist: () => {} });
  assert.ok(mount.textContent.includes("加载失败"));
});

test("detail 页面：指标接口失败只影响指标区块", async () => {
  stubFetch({ "/api/quotes/US/AAPL": QUOTE_DETAIL });
  const mount = h("div");
  await detail.renderDetail(mount, { params: { market: "US", symbol: "AAPL" }, meta: META, watchlist: [], setWatchlist: () => {} });
  const text = mount.textContent;
  assert.ok(text.includes("关键指标"));
  assert.ok(text.includes("指标加载失败"));
  assert.ok(text.includes("K 线数据加载失败"));
});

test("detail 页面：名称缺失时回退到代码", async () => {
  stubFetch({
    "/api/quotes/A/000001": {
      quote: { market: "A", symbol: "000001", name: null, close: null, change: null, change_pct: null, as_of: null },
      stats: [], recent_closes: [], source: null, data_gaps: [],
    },
  });
  const mount = h("div");
  await detail.renderDetail(mount, { params: { market: "A", symbol: "000001" }, meta: null, watchlist: [], setWatchlist: () => {} });
  assert.ok(mount.textContent.includes("000001"));
  assert.ok(mount.textContent.includes("—"));
});

test("kline 页面：周期与指标按钮 + 无图表库时的降级文案", async () => {
  delete globalThis.echarts;
  stubFetch({
    "/api/kline": { market: "A", symbol: "600519", adjust: "前复权(fqt=1)", source: "eastmoney", as_of: "2026-11-17", bars: BARS },
  });
  const mount = h("div");
  let chartState = null;
  await kline.renderKline(mount, { params: { market: "A", symbol: "600519" }, chartState: null, setChartState: (s) => { chartState = s; } });
  const text = mount.textContent;
  assert.ok(text.includes("600519"));
  assert.ok(text.includes("前复权"));
  assert.ok(text.includes("共 60 根"));
  assert.equal(chartState.period, "6M");
  const buttons = mount.findAll((n) => n.tagName === "BUTTON");
  assert.ok(buttons.some((b) => b.textContent === "1月"));
  assert.ok(buttons.some((b) => b.textContent === "MACD"));
});

test("kline 页面：十字光标联动显示 OHLC 与指标值", async () => {
  const handlers = fakeECharts();
  stubFetch({
    "/api/kline": { market: "A", symbol: "600519", adjust: "前复权(fqt=1)", source: "eastmoney", as_of: "2026-11-17", bars: BARS },
  });
  const mount = h("div");
  await kline.renderKline(mount, { params: { market: "A", symbol: "600519" }, chartState: null, setChartState: () => {} });
  const readout = mount.find((n) => n.className === "readout");
  assert.ok(readout.textContent.includes(BARS.at(-1).date));
  assert.ok(readout.textContent.includes("MA10"));
  assert.ok(readout.textContent.includes("开"));
  handlers.updateAxisPointer({ axesInfo: [{ axisDim: "x", value: 10 }] });
  assert.ok(readout.textContent.includes(BARS[10].date));
  delete globalThis.echarts;
});

test("kline 页面：读数面板默认显示当前周期最后一根 K 线", async () => {
  fakeECharts();
  const longBars = Array.from({ length: 200 }, (_, i) => ({
    date: `d${String(i).padStart(3, "0")}`, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 1000 + i,
  }));
  stubFetch({ "/api/kline": { market: "A", symbol: "600519", adjust: "前复权(fqt=1)", source: "eastmoney", as_of: "2026-11-17", bars: longBars } });
  const mount = h("div");
  await kline.renderKline(mount, { params: { market: "A", symbol: "600519" }, chartState: { period: "1M", indicators: ["MA"] }, setChartState: () => {} });
  const readout = mount.find((n) => n.className === "readout");
  assert.ok(readout.textContent.includes("d199"));
  assert.ok(!readout.textContent.includes("d100"));
  delete globalThis.echarts;
});

test("kline 页面：切换周期与指标会重建配置", async () => {
  delete globalThis.echarts;
  const seen = [];
  stubFetch({ "/api/kline": (url) => { seen.push(String(url)); return { market: "A", symbol: "600519", adjust: "前复权(fqt=1)", source: "eastmoney", as_of: "2026-11-17", bars: BARS }; } });
  const mount = h("div");
  const states = [];
  await kline.renderKline(mount, { params: { market: "A", symbol: "600519" }, chartState: null, setChartState: (s) => states.push({ ...s }) });
  const buttons = mount.findAll((n) => n.tagName === "BUTTON");
  const oneMonth = buttons.find((b) => b.textContent === "1月");
  oneMonth.dispatch("click");
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(buttons.find((b) => b.textContent === "1月").getAttribute("aria-pressed"), "true");
  const macd = mount.findAll((n) => n.tagName === "BUTTON").find((b) => b.textContent === "MACD");
  macd.dispatch("click");
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(macd.getAttribute("aria-pressed"), "true");
  assert.deepEqual(states.at(-1), { period: "1M", indicators: ["MA", "MACD"] });
  assert.ok(seen.length >= 3);
});

test("kline 页面：接口失败时提示降级", async () => {
  delete globalThis.echarts;
  stubFetch({});
  const mount = h("div");
  await kline.renderKline(mount, { params: { market: "A", symbol: "600519" }, chartState: null, setChartState: () => {} });
  assert.ok(mount.textContent.includes("加载失败"));
});

test("watchlist 页面：空态提示与列表渲染", async () => {
  globalThis.localStorage = createStorage();
  const emptyMount = h("div");
  await watchlistPage.renderWatchlist(emptyMount, { watchlist: [], setWatchlist: () => {} });
  assert.ok(emptyMount.textContent.includes("尚未添加自选股"));

  stubFetch({ "/api/quotes": { as_of: "2026-11-16", total: 1, rows: [ROWS[0]], indices: [] } });
  const mount = h("div");
  let next = null;
  await watchlistPage.renderWatchlist(mount, { watchlist: [{ market: "US", symbol: "AAPL" }], setWatchlist: (v) => { next = v; }, navigate: () => {} });
  assert.ok(mount.textContent.includes("AAPL"));
  const removeBtn = mount.findAll((n) => n.tagName === "BUTTON").find((n) => n.textContent === "移除");
  assert.ok(removeBtn);
  removeBtn.dispatch("click");
  assert.equal(next.length, 0);
  assert.ok(mount.textContent.includes("尚未添加自选股"));
});

test("watchlist 页面：相对强弱对比基准指数", async () => {
  globalThis.localStorage = createStorage();
  stubFetch({
    "/api/quotes": {
      as_of: "2026-11-16", total: 1, rows: [ROWS[0]],
      indices: [{ market: "US", symbol: "DJI", name: "道琼斯", change_pct: 0.1 }, { market: "US", symbol: "GSPC", name: "标普500", change_pct: -0.4 }],
    },
  });
  const mount = h("div");
  await watchlistPage.renderWatchlist(mount, { watchlist: [{ market: "US", symbol: "AAPL" }], setWatchlist: () => {} });
  const text = mount.textContent;
  assert.ok(text.includes("相对强弱"));
  assert.ok(text.includes("+0.92 pp"));
  const th = mount.findAll((n) => n.tagName === "TH").find((n) => n.textContent === "相对强弱");
  assert.ok(th.getAttribute("title").includes("标普500"));
});

test("watchlist 页面：批量删除与分组持久化", async () => {
  globalThis.localStorage = createStorage();
  const list = [{ market: "US", symbol: "AAPL", name: "Apple Inc." }, { market: "A", symbol: "600519", name: "贵州茅台" }];
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [] } });
  const mount = h("div");
  let current = list;
  await watchlistPage.renderWatchlist(mount, { watchlist: list, setWatchlist: (next) => { current = next; } });

  const groupInput = mount.find((n) => n.tagName === "INPUT" && n.getAttribute("aria-label") === "AAPL 分组");
  groupInput.dispatch("change", { target: { value: "核心" } });
  assert.equal(current[0].group, "核心");
  assert.ok(globalThis.localStorage.getItem("行情终端:v2:watchlist:items").includes("核心"));

  const selectAll = mount.find((n) => n.tagName === "INPUT" && n.getAttribute("aria-label") === "全选当前列表");
  selectAll.dispatch("change", { target: { checked: true } });
  const batch = mount.findAll((n) => n.tagName === "BUTTON").find((n) => n.textContent.startsWith("删除所选"));
  assert.equal(batch.textContent, "删除所选（2）");
  batch.dispatch("click");
  assert.equal(current.length, 0);
  assert.ok(mount.textContent.includes("自选股（0）"));
});

test("search 页面：空关键字提示与命中列表", async () => {
  const emptyMount = h("div");
  await searchPage.renderSearch(emptyMount, { query: "", navigate: () => {} });
  assert.ok(emptyMount.textContent.includes("输入关键字开始搜索"));

  stubFetch({ "/api/search": { query: "AAPL", rows: [ROWS[0]] } });
  const mount = h("div");
  await searchPage.renderSearch(mount, { query: "AAPL", navigate: () => {} });
  assert.ok(mount.textContent.includes("AAPL"));
});

test("search 页面：query 为对象时取 q 字段而不是渲染成 [object Object]", async () => {
  stubFetch({ "/api/search": { query: "AAPL", rows: [ROWS[0]] } });
  const mount = h("div");
  await searchPage.renderSearch(mount, { query: { q: "AAPL", theme: "light" }, navigate: () => {} });
  const input = mount.find((n) => n.tagName === "INPUT");
  assert.equal(input.value, "AAPL");
  assert.ok(!mount.textContent.includes("[object Object]"));
  assert.ok(mount.textContent.includes("Apple Inc."));
});

test("search 页面：命中片段高亮并展示市场、最近价与交易日", async () => {
  stubFetch({ "/api/search": { query: "AAPL", rows: [ROWS[0]] } });
  const mount = h("div");
  let navigated = null;
  await searchPage.renderSearch(mount, { query: "AAPL", navigate: (hash) => { navigated = hash; } });
  assert.deepEqual(mount.findAll((n) => n.tagName === "MARK").map((n) => n.textContent), ["AAPL"]);
  const text = mount.textContent;
  assert.ok(text.includes("美股"));
  assert.ok(text.includes("212.00"));
  assert.ok(text.includes("2026-11-16"));
  mount.findAll((n) => n.tagName === "TR")[1].dispatch("click");
  assert.equal(navigated, "#/stock/US/AAPL");
});

test("search 页面：无结果与接口失败分别呈现", async () => {
  stubFetch({ "/api/search": { query: "ZZZ", rows: [] } });
  const emptyMount = h("div");
  await searchPage.renderSearch(emptyMount, { query: "ZZZ", navigate: () => {} });
  assert.ok(emptyMount.textContent.includes("无匹配标的"));

  stubFetch({});
  const mount = h("div");
  await searchPage.renderSearch(mount, { query: "AAPL", navigate: () => {} });
  assert.ok(mount.textContent.includes("搜索失败"));
});
test("overview 页面：从链接还原市场与排序，并把变更同步回 hash 与本地偏好", async () => {
  const calls = installHistory();
  globalThis.location.hash = "#/overview?theme=dark";
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [] } });
  const mount = h("div");
  await overview.renderOverview(mount, { meta: META, navigate: () => {}, query: { market: "US", sort: "close", dir: "asc" } });
  assert.ok(mount.textContent.includes("共 1 条"));
  const ascHeader = mount.findAll((n) => n.tagName === "TH").find((n) => n.getAttribute("aria-sort") === "ascending");
  assert.ok(ascHeader && ascHeader.textContent.includes("最新价"));
  // 初始状态只读不写：打开分享链接不覆盖本地偏好，用户改动后才写回
  assert.equal(globalThis.localStorage.getItem("行情终端:v2:overview:market"), null);
  mount.findAll((n) => n.tagName === "BUTTON").find((b) => b.textContent === "A 股").dispatch("click");
  assert.equal(calls.at(-1), "#/overview?theme=dark&market=A&sort=close&dir=asc");
  assert.equal(globalThis.localStorage.getItem("行情终端:v2:overview:market"), '"A"');
});

test("kline 页面：从链接还原周期与指标，并持久化图例选择", async () => {
  const calls = installHistory();
  const handlers = fakeECharts();
  stubFetch({ "/api/kline": { market: "A", symbol: "600519", adjust: "前复权(fqt=1)", source: "eastmoney", as_of: "2026-11-17", bars: BARS } });
  const mount = h("div");
  await kline.renderKline(mount, {
    params: { market: "A", symbol: "600519" }, chartState: null, setChartState: () => {},
    query: { period: "1M", ind: "MA,MACD" },
  });
  const buttons = mount.findAll((n) => n.tagName === "BUTTON");
  assert.equal(buttons.find((b) => b.textContent === "1月").getAttribute("aria-pressed"), "true");
  assert.equal(buttons.find((b) => b.textContent === "MACD").getAttribute("aria-pressed"), "true");
  assert.ok(calls.at(-1).includes("period=1M"));
  assert.ok(calls.at(-1).includes("ind=MA%2CMACD"));
  assert.equal(globalThis.localStorage.getItem("行情终端:v2:kline:period"), '"1M"');
  handlers.legendselectchanged({ selected: { MA10: false } });
  assert.ok(globalThis.localStorage.getItem("行情终端:v2:kline:legend").includes("MA10"));
  delete globalThis.echarts;
});

test("search 页面：关键字同步到 hash query", async () => {
  const calls = installHistory();
  stubFetch({ "/api/search": { query: "AAPL", rows: [ROWS[0]] } });
  const mount = h("div");
  await searchPage.renderSearch(mount, { query: { q: "AAPL" }, navigate: () => {} });
  assert.equal(calls.at(-1), "#/overview?q=AAPL");
});

test("watchlist 页面：按链接中的分组筛选", async () => {
  const list = [{ market: "US", symbol: "AAPL", name: "Apple Inc.", group: "核心" }, { market: "A", symbol: "600519", name: "贵州茅台" }];
  stubFetch({ "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [] } });
  const mount = h("div");
  await watchlistPage.renderWatchlist(mount, { watchlist: list, setWatchlist: () => {}, query: { group: "核心" } });
  const text = mount.textContent;
  assert.ok(text.includes("AAPL"));
  assert.ok(!text.includes("贵州茅台"));
  assert.equal(mount.find((n) => n.tagName === "SELECT").value, "核心");
});

test("页面：数据更新通过 announce 播报给屏幕阅读器", async () => {
  const messages = [];
  stubFetch({
    "/api/quotes/US/AAPL": QUOTE_DETAIL,
    "/api/quotes": { as_of: "2026-11-17", total: 2, rows: ROWS, indices: [] },
  });
  const overviewMount = h("div");
  await overview.renderOverview(overviewMount, { meta: META, navigate: () => {}, announce: (m) => messages.push(m) });
  const detailMount = h("div");
  await detail.renderDetail(detailMount, { params: { market: "US", symbol: "AAPL" }, meta: META, watchlist: [], setWatchlist: () => {}, announce: (m) => messages.push(m) });
  assert.ok(messages.some((m) => m.includes("行情已更新，共 2 条")));
  assert.ok(messages.some((m) => m.includes("Apple Inc.") && m.includes("212.00")));
});
