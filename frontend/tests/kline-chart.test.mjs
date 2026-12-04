import assert from "node:assert/strict";
import test from "node:test";
import { installDom } from "./dom-shim.mjs";

installDom();

const { mountKlineChart, loadECharts, readChartTheme } = await import("../app/components/kline-chart.js");
const { h } = await import("../app/core/dom.js");

const BARS = Array.from({ length: 30 }, (_, i) => ({
  date: `d${i}`, open: 10 + i, high: 11 + i, low: 9 + i, close: 10.5 + i, volume: 100 + i,
}));

test("mountKlineChart: 无数据时给出明确降级文案", async () => {
  const host = h("div");
  const handle = await mountKlineChart(host, { bars: [] });
  assert.equal(handle, null);
  assert.ok(host.textContent.includes("暂无 K 线数据"));
});

test("mountKlineChart: 图表库不可用时降级而不抛错", async () => {
  delete globalThis.echarts;
  const host = h("div");
  const handle = await mountKlineChart(host, { bars: BARS, indicators: ["MA"] });
  assert.equal(handle, null);
  assert.ok(host.textContent.includes("图表不可用"));
});

test("mountKlineChart: 图表库可用时 setOption、绑定读数事件并支持销毁", async () => {
  const calls = [];
  const handlers = {};
  const fakeChart = {
    setOption: (option, notMerge) => calls.push(["setOption", option.series.length, notMerge]),
    on: (type, fn) => { handlers[type] = fn; },
    resize: () => calls.push(["resize"]),
    dispose: () => calls.push(["dispose"]),
  };
  globalThis.echarts = { init: () => fakeChart };
  const host = h("div");
  const seen = [];
  const handle = await mountKlineChart(host, { bars: BARS, indicators: ["MA", "MACD"], days: 20, onPointer: (index) => seen.push(index) });
  assert.ok(handle && handle.chart === fakeChart);
  assert.deepEqual(calls[0].slice(0, 2), ["setOption", 8]);  // K线 + 3 MA + 成交量 + MACD/DIF/DEA
  assert.equal(calls[0][2], true);
  assert.equal(host.getAttribute("role"), "img");
  assert.ok(host.getAttribute("aria-label").includes("共 20 根"));
  handlers.updateAxisPointer({ axesInfo: [{ axisDim: "y", value: 1 }, { axisDim: "x", value: 7 }] });
  assert.deepEqual(seen, [7]);
  const legend = {};
  handlers.legendselectchanged({ selected: { MA10: false } });
  assert.equal(handle.model.bars.length, 20);
  handle.destroy();
  assert.deepEqual(calls.at(-1), ["dispose"]);
  delete globalThis.echarts;
});

test("mountKlineChart: update 复用实例、ResizeObserver 防抖与销毁", async () => {
  const calls = [];
  let observed = null;
  let disconnected = false;
  globalThis.ResizeObserver = class {
    constructor(fn) { observed = fn; }
    observe() {}
    disconnect() { disconnected = true; }
  };
  const fakeChart = {
    setOption: (option) => calls.push(option.series.length),
    on: () => {},
    resize: () => calls.push("resize"),
    dispose: () => calls.push("dispose"),
  };
  globalThis.echarts = { init: () => fakeChart };
  const host = h("div");
  const handle = await mountKlineChart(host, { bars: BARS, indicators: ["MA"], days: 30 });
  assert.equal(handle.model.bars.length, 30);
  handle.update({ bars: BARS, indicators: ["MA", "MACD"], days: 10 });
  assert.equal(handle.model.bars.length, 10);
  assert.equal(calls.at(-1), 8);
  observed();
  observed();
  await new Promise((resolve) => setTimeout(resolve, 220));
  assert.equal(calls.filter((call) => call === "resize").length, 1);
  handle.destroy();
  assert.equal(disconnected, true);
  assert.equal(calls.at(-1), "dispose");
  delete globalThis.echarts;
  delete globalThis.ResizeObserver;
});

test("loadECharts: 已存在全局 echarts 时直接复用", async () => {
  const fake = { init: () => ({}) };
  globalThis.echarts = fake;
  assert.equal(await loadECharts(), fake);
  delete globalThis.echarts;
});

test("readChartTheme: 无 getComputedStyle 时回落默认主题", () => {
  const theme = readChartTheme();
  assert.equal(typeof theme.up, "string");
  assert.equal(typeof theme.grid, "string");
});
