import assert from "node:assert/strict";
import test from "node:test";
import { installDom } from "./dom-shim.mjs";

installDom();

const math = await import("../app/charts/indicator-math.js");
const options = await import("../app/charts/kline-options.js");
const spark = await import("../app/charts/sparkline.js");
const theme = await import("../app/charts/chart-theme.js");

const makeBars = (n = 80) => Array.from({ length: n }, (_, i) => ({
  date: `d${i}`,
  open: 10 + i * 0.1,
  high: 10.5 + i * 0.1,
  low: 9.5 + i * 0.1,
  close: 10 + i * 0.1,
  volume: 1000 + i,
}));

test("sma: 窗口内均值，前 n-1 为 null", () => {
  assert.deepEqual(math.sma([1, 2, 3, 4, 5], 3), [null, null, 2, 3, 4]);
  assert.deepEqual(math.sma([1, 2], 3), [null, null]);
  assert.deepEqual(math.sma([1, 2, 3], 0), [null, null, null]);
});

test("sma: 遇到空值后重新累积而不是静默补零", () => {
  const out = math.sma([1, null, 3, 4, 5], 2);
  assert.equal(out[0], null);
  assert.equal(out[1], null);
  assert.equal(out[2], null);
  assert.equal(out[3], 3.5);
  assert.equal(out[4], 4.5);
});

test("ema: 首值即种子，窗口未满不输出", () => {
  const out = math.ema([1, 2, 3, 4], 2);
  assert.equal(out[0], null);
  assert.ok(Math.abs(out[1] - 1.6666666) < 1e-6);
  assert.ok(out[3] > out[1]);
});

test("boll: 上下轨对称且中轨等于均线", () => {
  const closes = Array.from({ length: 30 }, (_, i) => 10 + Math.sin(i));
  const band = math.boll(closes, 20, 2);
  const mid = math.sma(closes, 20);
  assert.deepEqual(band.mid, mid);
  const idx = 25;
  assert.ok(Math.abs((band.upper[idx] - mid[idx]) - (mid[idx] - band.lower[idx])) < 1e-9);
  assert.equal(band.upper[5], null);
});

test("macd: 慢线窗口未满时 dif 为 null，hist=2*(dif-dea)", () => {
  const closes = Array.from({ length: 60 }, (_, i) => 100 + i);
  const m = math.macd(closes);
  assert.equal(m.dif[10], null);
  const last = m.dif.length - 1;
  assert.ok(Math.abs(m.hist[last] - 2 * (m.dif[last] - m.dea[last])) < 1e-9);
});

test("rsi: 全涨为 100，全平为 50，取值在 [0,100]", () => {
  const up = math.rsi(Array.from({ length: 20 }, (_, i) => 10 + i), 14);
  assert.equal(Math.round(up[19]), 100);
  const flat = math.rsi(Array.from({ length: 20 }, () => 10), 14);
  assert.equal(flat[19], 50);
  const mixed = math.rsi([10, 11, 10, 12, 9, 13, 12, 14, 11, 15, 14, 16, 15, 17, 16, 18], 14);
  for (const value of mixed) {
    if (value !== null) assert.ok(value >= 0 && value <= 100);
  }
});

test("sliceBars: 按天数取尾部，null 表示全量", () => {
  const bars = makeBars(10);
  assert.equal(options.sliceBars(bars, 3).length, 3);
  assert.equal(options.sliceBars(bars, null).length, 10);
  assert.equal(options.sliceBars(bars, 999).length, 10);
});

test("buildCandles: ECharts 需要 [open, close, low, high] 顺序", () => {
  const candles = options.buildCandles([{ open: 1, close: 2, low: 0.5, high: 2.5 }]);
  assert.deepEqual(candles, [[1, 2, 0.5, 2.5]]);
});

test("buildKlineOption: 默认输出 K 线 + 均线 + 成交量", () => {
  const option = options.buildKlineOption({ bars: makeBars(80) });
  const names = option.series.map((s) => s.name);
  assert.deepEqual(names, ["K线", "MA10", "MA20", "MA60", "成交量"]);
  assert.equal(option.grid.length, 2);
  assert.equal(option.animation, false);
  assert.equal(option.tooltip.show, false);
  assert.equal(option.series[0].type, "candlestick");
  assert.deepEqual(option.legend.data, names);
});

test("buildKlineOption: 指标开关改变副图与序列", () => {
  const withMacd = options.buildKlineOption({ bars: makeBars(80), indicators: ["MACD"] });
  assert.equal(withMacd.grid.length, 3);
  assert.ok(withMacd.series.some((s) => s.name === "MACD"));
  assert.ok(!withMacd.series.some((s) => s.name === "MA10"));
  const withRsi = options.buildKlineOption({ bars: makeBars(80), indicators: ["RSI"] });
  assert.ok(withRsi.series.some((s) => s.name === "RSI14"));
  assert.deepEqual([withRsi.yAxis[2].min, withRsi.yAxis[2].max], [0, 100]);
  const withBoll = options.buildKlineOption({ bars: makeBars(80), indicators: ["BOLL"] });
  assert.equal(withBoll.series.filter((s) => String(s.name).startsWith("BOLL-")).length, 3);
});

test("buildKlineOption: MACD 与 RSI 同时开启各占独立栅格", () => {
  const option = options.buildKlineOption({ bars: makeBars(80), indicators: ["MACD", "RSI"] });
  assert.equal(option.grid.length, 4);
  assert.notEqual(option.grid[2].top, option.grid[3].top);
  const rsi = option.series.find((s) => s.name === "RSI14");
  const macd = option.series.find((s) => s.name === "MACD");
  assert.equal(rsi.xAxisIndex, 3);
  assert.equal(macd.xAxisIndex, 2);
  assert.deepEqual([option.yAxis[3].min, option.yAxis[3].max], [0, 100]);
});

test("buildKlineOption: 图例选中状态与主题参数透传", () => {
  const option = options.buildKlineOption({
    bars: makeBars(30), legendSelected: { MA10: false }, theme: { ...theme.DEFAULT_CHART_THEME, up: "red" },
  });
  assert.deepEqual(option.legend.selected, { MA10: false });
  assert.equal(option.series[0].itemStyle.color, "red");
});

test("findGapRanges / markArea: OHLC 缺失区间以背景色带标注", () => {
  const bars = makeBars(20);
  bars[5] = { ...bars[5], close: null };
  bars[6] = { ...bars[6], open: null };
  const ranges = options.findGapRanges(bars);
  assert.deepEqual(ranges, [{ from: "d5", to: "d6", fromIndex: 5, toIndex: 6 }]);
  const option = options.buildKlineOption({ bars });
  assert.equal(option.series[0].markArea.data.length, 1);
  assert.deepEqual(option.series[0].markArea.data[0], [{ name: "缺口", xAxis: "d5" }, { xAxis: "d7" }]);
  const clean = options.buildKlineOption({ bars: makeBars(20) });
  assert.equal(clean.series[0].markArea, undefined);
  assert.deepEqual(options.findGapRanges([]), []);
});

test("buildIndicatorModel / readoutFromModel: 十字光标读数含 OHLC 与指标值", () => {
  const model = options.buildIndicatorModel({ bars: makeBars(80), indicators: ["MA", "BOLL", "MACD", "RSI"] });
  const last = options.readoutFromModel(model, 79);
  assert.equal(last.date, "d79");
  assert.ok(Math.abs(last.close - 17.9) < 1e-9);
  assert.ok(last.changePct > 0);
  assert.equal(typeof last.ma[10], "number");
  assert.equal(typeof last.boll.upper, "number");
  assert.equal(typeof last.macd.hist, "number");
  assert.equal(typeof last.rsi, "number");
  assert.equal(options.readoutFromModel(model, 0).changePct, null);
  assert.equal(options.readoutFromModel(model, 999), null);
  const minimal = options.buildIndicatorModel({ bars: makeBars(10), indicators: [] });
  assert.equal(options.readoutFromModel(minimal, 9).ma, null);
});

test("describeKline: 生成图表文字摘要", () => {
  assert.ok(options.describeKline(options.buildIndicatorModel({ bars: makeBars(80) })).includes("共 80 根"));
  assert.equal(options.describeKline({ bars: [] }), "K 线图：暂无数据");
});

test("themeFromCss: 读取 CSS 变量，缺失时回落默认值", () => {
  const values = { "--up": "#aa0000", "--chart-grid": "rgba(1,2,3,.2)" };
  const resolved = theme.themeFromCss((name) => values[name] ?? "");
  assert.equal(resolved.up, "#aa0000");
  assert.equal(resolved.grid, "rgba(1,2,3,.2)");
  assert.equal(resolved.down, theme.DEFAULT_CHART_THEME.down);
});

test("sparklineModel: 生成 path，缺口处断开，数据不足返回 null", () => {
  const model = spark.sparklineModel([1, 2, 3], { width: 32, height: 16 });
  assert.ok(model.d.startsWith("M"));
  assert.ok(model.d.includes(" L"));
  assert.equal(model.direction, "up");
  assert.equal(model.min, 1);
  assert.equal(model.max, 3);
  const gapped = spark.sparklineModel([1, null, 3], { width: 32, height: 16 });
  assert.equal(gapped.d.split("M").length - 1, 2);
  assert.equal(spark.sparklineModel([1]), null);
  assert.equal(spark.sparklineModel([]), null);
  assert.equal(spark.sparklineModel([2, 2]).direction, "flat");
});

test("rangePosition: 52 周位置归一到 0–100，退化区间返回 null", () => {
  assert.deepEqual(spark.rangePosition([15], [20], [10]), { high: 20, low: 10, position: 50 });
  assert.equal(spark.rangePosition([15], [10], [10]), null);
  assert.equal(spark.rangePosition([null], [], []), null);
});
