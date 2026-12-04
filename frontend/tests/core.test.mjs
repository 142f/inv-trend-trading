import assert from "node:assert/strict";
import test from "node:test";
import { installDom, createStorage } from "./dom-shim.mjs";

installDom();

const format = await import("../app/core/format.js");
const http = await import("../app/core/http.js");
const watchlist = await import("../app/core/watchlist.js");
const actions = await import("../app/core/watchlist-actions.js");
const router = await import("../app/core/router.js");
const dom = await import("../app/core/dom.js");
const store = await import("../app/core/store.js");

test("format: NULL 值统一渲染为占位符，不补零", () => {
  assert.equal(format.formatNumber(null), "—");
  assert.equal(format.formatPercent(undefined), "—");
  assert.equal(format.formatVolume(null), "—");
  assert.equal(format.formatNumber(Number.NaN), "—");
});

test("format: 数字/百分比/成交量口径", () => {
  assert.equal(format.formatPrice(1234.5), "1,234.50");
  assert.equal(format.formatPercent(2.345), "+2.35%");
  assert.equal(format.formatPercent(-1), "-1.00%");
  assert.equal(format.formatVolume(123456789), "1.23亿");
  assert.equal(format.formatVolume(12345), "1.23万");
  assert.equal(format.formatVolume(999), "999");
});

test("format: 涨跌方向与相对时间", () => {
  assert.equal(format.trendClass(1), "up");
  assert.equal(format.trendClass(-1), "down");
  assert.equal(format.trendClass(0), "flat");
  assert.equal(format.trendClass(null), "flat");
  const now = Date.parse("2026-11-18T00:00:00Z");
  assert.equal(format.formatRelativeTime("2026-11-17T23:59:30Z", now), "刚刚");
  assert.equal(format.formatRelativeTime("2026-11-17T22:00:00Z", now), "2 小时前");
  assert.equal(format.formatRelativeTime(null, now), "—");
  assert.equal(format.marketLabel("HK"), "港股");
  assert.equal(format.formatDateTime("2026-11-17T16:49:10.677884+00:00"), "2026-11-18 00:49 (UTC+8)");
  assert.equal(format.formatDateTime(null), "—");
  assert.equal(format.formatDateTime("not-a-date"), "—");
});

test("http: buildUrl 只拼接非空查询参数", () => {
  assert.equal(http.buildUrl("/quotes", { market: "US", q: "", limit: 0 }), "/api/quotes?market=US&limit=0");
  assert.equal(http.buildUrl("/meta"), "/api/meta");
});

test("http: 4xx 立即失败且不重试", async () => {
  let calls = 0;
  const fetchImpl = async () => { calls += 1; return { ok: false, status: 404, json: async () => ({ detail: "nope" }) }; };
  await assert.rejects(() => http.requestJson("/quotes/US/NOPE", { fetchImpl, retries: 2 }), /404/);
  assert.equal(calls, 1);
});

test("http: 5xx 重试后抛错", async () => {
  let calls = 0;
  const fetchImpl = async () => { calls += 1; return { ok: false, status: 500, json: async () => null }; };
  await assert.rejects(() => http.requestJson("/meta", { fetchImpl, retries: 1 }), http.HttpError);
  assert.equal(calls, 2);
});

test("http: 成功返回 JSON，并带 Accept 头", async () => {
  let seen = null;
  const fetchImpl = async (url, init) => { seen = { url, init }; return { ok: true, status: 200, json: async () => ({ ok: 1 }) }; };
  const payload = await http.requestJson("/meta", { fetchImpl });
  assert.deepEqual(payload, { ok: 1 });
  assert.equal(seen.init.headers.Accept, "application/json");
});

test("http: 超时归一到 HttpError", async () => {
  const fetchImpl = (_url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener("abort", () => {
      const error = new Error("aborted");
      error.name = "AbortError";
      reject(error);
    });
  });
  await assert.rejects(() => http.requestJson("/meta", { fetchImpl, retries: 0, timeoutMs: 10 }), /超时/);
});

test("http: api 门面覆盖全部端点", () => {
  const names = Object.keys(http.api).sort();
  assert.deepEqual(names, ["indicators", "kline", "meta", "quote", "quotes", "search"]);
});

test("watchlist: 去重、上限、增删与持久化", () => {
  let list = [];
  list = watchlist.addToWatchlist(list, { market: "us", symbol: "aapl", name: "Apple" });
  list = watchlist.addToWatchlist(list, { market: "US", symbol: "AAPL" });
  assert.equal(list.length, 1);
  assert.equal(list[0].symbol, "AAPL");
  assert.deepEqual(watchlist.normalizeSymbol({ market: "", symbol: "X" }), null);
  list = watchlist.addToWatchlist(list, { market: "A", symbol: "600519" });
  assert.equal(list.length, 2);
  list = watchlist.removeFromWatchlist(list, "us", "aapl");
  assert.deepEqual(list.map((item) => item.symbol), ["600519"]);
  list = watchlist.toggleWatchlist(list, { market: "A", symbol: "600519" });
  assert.equal(list.length, 0);
  const capped = watchlist.addToWatchlist([], { market: "US", symbol: "AAA" }, 0);
  assert.equal(capped.length, 0);
});

test("watchlist: storage 读写容错", () => {
  const storage = createStorage();
  assert.equal(actions.loadWatchlist(storage).length, 0);
  const next = actions.toggleAndPersist([], { market: "US", symbol: "MSFT" }, storage);
  assert.equal(next.length, 1);
  assert.equal(actions.loadWatchlist(storage)[0].symbol, "MSFT");
  assert.equal(actions.isInWatchlist(next, "us", "msft"), true);
  const broken = { getItem: () => "{not-json", setItem: () => {} };
  assert.deepEqual(watchlist.readWatchlist(broken), []);
  const throwing = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
  assert.deepEqual(watchlist.readWatchlist(throwing), []);
  assert.equal(watchlist.writeWatchlist(throwing, []), false);
});

test("router: parseHash / matchRoute / toHash 往返", () => {
  const parsed = router.parseHash("#/stock/US/AAPL?tab=fund");
  assert.deepEqual(parsed.segments, ["stock", "US", "AAPL"]);
  assert.equal(parsed.query.tab, "fund");
  const matched = router.matchRoute(parsed.segments, router.ROUTE_TABLE);
  assert.equal(matched.name, "detail");
  assert.deepEqual(matched.params, { market: "US", symbol: "AAPL" });
  assert.equal(router.matchRoute(["nope"], router.ROUTE_TABLE), null);
  assert.equal(router.toHash("kline", { market: "A", symbol: "600519" }), "#/kline/A/600519");
  assert.equal(router.toHash("search", {}, { q: "茅台" }), "#/search?q=%E8%8C%85%E5%8F%B0");
  assert.equal(router.toHash("unknown"), "#/overview");
});

test("router: createRouter 解析默认路由并响应 hashchange", () => {
  const seen = [];
  const listeners = {};
  const win = {
    location: { hash: "" },
    addEventListener: (type, fn) => { listeners[type] = fn; },
  };
  const r = router.createRouter({ mount: (route) => seen.push(route.name), win });
  assert.deepEqual(seen, ["overview"]);
  win.location.hash = "#/watchlist";
  listeners.hashchange();
  assert.deepEqual(seen, ["overview", "watchlist"]);
  assert.equal(r.getCurrent().name, "watchlist");
});

test("dom: h() 构建属性、类名、事件与文本子节点", () => {
  const clicks = [];
  const node = dom.h("button", { class: "btn", "aria-label": "x", dataset: { id: "1" }, onclick: () => clicks.push(1) },
    "文字", null, undefined, dom.h("span", { text: "子节点" }));
  assert.equal(node.className, "btn");
  assert.equal(node.getAttribute("aria-label"), "x");
  assert.equal(node.dataset.id, "1");
  assert.equal(node.children.length, 2);
  node.dispatch("click");
  assert.deepEqual(clicks, [1]);
  assert.equal(dom.h("div", { text: "abc" }).textContent, "abc");
});

test("store: 订阅与函数式更新", () => {
  const s = store.createStore({ count: 0 });
  const seen = [];
  const off = s.subscribe((state) => seen.push(state.count));
  s.setState({ count: 1 });
  s.setState((prev) => ({ count: prev.count + 1 }));
  assert.deepEqual(seen, [1, 2]);
  off();
  s.setState({ count: 9 });
  assert.deepEqual(seen, [1, 2]);
  assert.equal(store.appStore.getState().theme, "dark");
});
test("format: 绝对时间统一 Asia/Shanghai 并标注偏移", () => {
  assert.equal(format.formatDateTime("2026-11-17T16:49:10+00:00"), "2026-11-18 00:49 (UTC+8)");
  assert.equal(format.formatDateTime("2026-11-18T00:30:00+08:00"), "2026-11-18 00:30 (UTC+8)");
  assert.equal(format.formatDateTime("2026-11-18T02:30:00+09:00"), "2026-11-18 01:30 (UTC+8)");
});

test("format: 振幅/相对强弱/百分点口径，缺失不补零", () => {
  assert.equal(format.formatAmplitudePct(12.32, 12.11, 12.3), "1.71%");
  assert.equal(format.formatAmplitudePct(12.32, null, 12.3), "—");
  assert.equal(format.formatAmplitudePct(12.32, 12.11, 0), "—");
  assert.equal(format.relativeStrength(1.5, -0.5), 2);
  assert.equal(format.relativeStrength(null, -0.5), null);
  assert.equal(format.formatPoints(2), "+2.00 pp");
  assert.equal(format.formatPoints(-0.5), "-0.50 pp");
  assert.equal(format.formatPoints(null), "—");
  assert.equal(format.trendArrow(1), "▲");
  assert.equal(format.trendArrow(-1), "▼");
  assert.equal(format.trendArrow(null), "–");
  assert.equal(format.priceDigits({ price_digits: 3 }), 3);
  assert.equal(format.priceDigits({ price_digits: null }), 2);
  assert.equal(format.priceDigits({}), 2);
  assert.equal(format.priceDigits({ price_digits: 0 }), 0);
  assert.equal(format.currencyOf("HK"), "HKD");
});

test("format: highlightParts 只切出命中片段且大小写不敏感", () => {
  assert.deepEqual(format.highlightParts("Apple Inc.", "app"), [{ text: "App", hit: true }, { text: "le Inc.", hit: false }]);
  assert.deepEqual(format.highlightParts("AAPL", "aapl"), [{ text: "AAPL", hit: true }]);
  assert.deepEqual(format.highlightParts("AAPL", ""), [{ text: "AAPL", hit: false }]);
  assert.deepEqual(format.highlightParts("AAPL", "zz"), [{ text: "AAPL", hit: false }]);
  assert.deepEqual(format.highlightParts(null, "a"), [{ text: "", hit: false }]);
});

test("watchlist: 分组、排序与批量删除", () => {
  let list = [];
  list = watchlist.addToWatchlist(list, { market: "US", symbol: "AAPL", group: "核心" });
  list = watchlist.addToWatchlist(list, { market: "A", symbol: "600519" });
  list = watchlist.addToWatchlist(list, { market: "HK", symbol: "00700" });
  assert.equal(list[1].group, "默认分组");
  list = watchlist.setGroup(list, "us", "aapl", " 观察 ");
  assert.equal(list[0].group, "观察");
  list = watchlist.setGroup(list, "US", "AAPL", "");
  assert.equal(list[0].group, "默认分组");
  assert.deepEqual(watchlist.groupNames(watchlist.setGroup(list, "US", "AAPL", "核心")), ["默认分组", "核心"]);
  assert.deepEqual(watchlist.moveItem(list, 0, 2).map((item) => item.symbol), ["600519", "00700", "AAPL"]);
  assert.equal(watchlist.moveItem(list, 0, 9), list);
  assert.equal(watchlist.moveItem(list, 1, 1), list);
  assert.deepEqual(watchlist.removeMany(list, ["us:aapl", "HK:00700"]).map((item) => item.symbol), ["600519"]);
  const storage = createStorage({ "inv.watchlist.v1": JSON.stringify([{ market: "US", symbol: "AAPL", group: "核心" }]) });
  assert.equal(watchlist.readWatchlist(storage)[0].group, "核心");
});

test("benchmark: 优先约定基准，缺失时回退该市场首个指数", async () => {
  const benchmark = await import("../app/core/benchmark.js");
  const indices = [
    { market: "US", symbol: "DJI", name: "道琼斯", change_pct: 0.1 },
    { market: "US", symbol: "GSPC", name: "标普500", change_pct: -0.4 },
    { market: "A", symbol: "SH000001", name: "上证指数", change_pct: -0.5 },
  ];
  assert.equal(benchmark.pickBenchmark(indices, "US").symbol, "GSPC");
  assert.equal(benchmark.pickBenchmark(indices, "A").symbol, "SH000001");
  assert.equal(benchmark.pickBenchmark(indices, "HK"), null);
  assert.equal(benchmark.pickBenchmark([{ market: "US", symbol: "IXIC" }], "US").symbol, "IXIC");
});

test("dom: fragment 批量组装后一次挂载，closest 支持事件委托", () => {
  const row = dom.h("tr", { "data-key": "US:AAPL" }, dom.h("td", {}, dom.h("a", { text: "AAPL" })));
  const frag = dom.fragment(row, dom.h("tr", { "data-key": "A:600519" }));
  const tbody = dom.h("tbody");
  tbody.append(frag);
  assert.equal(tbody.children.length, 2);
  const link = row.children[0].children[0];
  assert.equal(dom.closestFrom(link, "tr[data-key]"), row);
  assert.equal(dom.closestFrom(link, "table"), null);
  assert.equal(dom.closestFrom(null, "tr"), null);
});
test("virtual-list: computeWindow 窗口与占位高度", async () => {
  const { computeWindow } = await import("../app/core/virtual-list.js");
  assert.deepEqual(computeWindow({ scrollTop: 0, viewportHeight: 400, rowHeight: 44, count: 200, overscan: 8 }), { start: 0, end: 18, topPad: 0, bottomPad: 8008, virtual: true });
  assert.deepEqual(computeWindow({ scrollTop: 4400, viewportHeight: 400, rowHeight: 44, count: 200, overscan: 8 }), { start: 92, end: 118, topPad: 4048, bottomPad: 3608, virtual: true });
  const atEnd = computeWindow({ scrollTop: 8400, viewportHeight: 400, rowHeight: 44, count: 200, overscan: 8 });
  assert.deepEqual([atEnd.end, atEnd.bottomPad], [200, 0]);
  assert.deepEqual(computeWindow({ scrollTop: 0, viewportHeight: 0, rowHeight: 44, count: 5 }), { start: 0, end: 5, topPad: 0, bottomPad: 0, virtual: false });
  assert.deepEqual(computeWindow({ scrollTop: 0, viewportHeight: 400, rowHeight: 0, count: 5 }), { start: 0, end: 5, topPad: 0, bottomPad: 0, virtual: false });
  assert.deepEqual(computeWindow({ viewportHeight: 400, rowHeight: 44, count: 0 }), { start: 0, end: 0, topPad: 0, bottomPad: 0, virtual: true });
});

test("perf: measureSync 记录耗时到 __perf，首屏时刻只记一次", async () => {
  const perfMod = await import("../app/core/perf.js");
  assert.equal(perfMod.measureSync("test:op", () => 42), 42);
  assert.equal(typeof globalThis.__perf.measures["test:op"], "number");
  assert.ok(globalThis.__perf.measures["test:op"] >= 0);
  const first = perfMod.markFirstInteractive();
  assert.ok(first > 0);
  assert.equal(perfMod.markFirstInteractive(), first);
});
test("prefs: 版本化键读写，损坏与异常存储回落默认值", async () => {
  const prefs = await import("../app/core/prefs.js");
  assert.equal(prefs.prefKey("overview", "market"), "行情终端:v2:overview:market");
  const storage = createStorage();
  assert.equal(prefs.readPref("overview", "market", "ALL", storage), "ALL");
  assert.equal(prefs.writePref("overview", "sort", { key: "close", direction: "asc" }, storage), true);
  assert.deepEqual(prefs.readPref("overview", "sort", null, storage), { key: "close", direction: "asc" });
  assert.equal(prefs.readPref("overview", "sort", null, { getItem: () => "{bad" }), null);
  const throwing = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
  assert.equal(prefs.readPref("overview", "market", "ALL", throwing), "ALL");
  assert.equal(prefs.writePref("overview", "market", "A", throwing), false);
});

test("router: replaceQuery 合并/删除参数并走 replaceState（不触发 hashchange）", () => {
  const calls = [];
  const win = { location: { hash: "#/overview?theme=dark&market=US" }, history: { replaceState: (_s, _t, url) => calls.push(url) } };
  assert.equal(router.replaceQuery({ market: "A", sort: "close" }, win), "#/overview?theme=dark&market=A&sort=close");
  assert.equal(router.replaceQuery({ market: undefined }, win), "#/overview?theme=dark");
  assert.equal(router.replaceQuery({ q: "茅台" }, { location: { hash: "#/search" } }), "#/search?q=%E8%8C%85%E5%8F%B0");
  assert.deepEqual(calls, ["#/overview?theme=dark&market=A&sort=close", "#/overview?theme=dark"]);
});
