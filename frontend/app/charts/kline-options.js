/** ECharts 配置构建（纯函数）：主题由调用方传入，图表库统一为 ECharts。 */
import { boll, macd, rsi, sma } from "./indicator-math.js";
import { DEFAULT_CHART_THEME } from "./chart-theme.js";

export const CHART_THEME = DEFAULT_CHART_THEME;

export function buildCandles(bars) {
  // ECharts candlestick 数据顺序：[open, close, low, high]
  return bars.map((b) => [b.open, b.close, b.low, b.high]);
}

export function sliceBars(bars, days) {
  if (!days || days >= bars.length) return bars.slice();
  return bars.slice(bars.length - days);
}

/** 数据缺口区间：OHLC 任一为空（或非数值）的 bar 连续段。 */
export function findGapRanges(bars) {
  const list = bars ?? [];
  const isGap = (bar) => !bar || ["open", "high", "low", "close"].some((field) => {
    const value = bar[field];
    return value === null || value === undefined || !Number.isFinite(Number(value));
  });
  const ranges = [];
  let start = null;
  list.forEach((bar, index) => {
    if (isGap(bar) && start === null) start = index;
    if (!isGap(bar) && start !== null) {
      ranges.push({ from: list[start].date, to: list[index - 1].date, fromIndex: start, toIndex: index - 1 });
      start = null;
    }
  });
  if (start !== null) ranges.push({ from: list[start].date, to: list.at(-1).date, fromIndex: start, toIndex: list.length - 1 });
  return ranges;
}

/** 指标序列模型：option 与十字光标读数共用同一份计算结果。 */
export function buildIndicatorModel({ bars, indicators = ["MA"], days = null } = {}) {
  const view = sliceBars(bars ?? [], days);
  const closes = view.map((bar) => (bar?.close === null || bar?.close === undefined ? null : bar.close));
  const active = new Set(indicators);
  const model = {
    bars: view,
    dates: view.map((bar) => bar.date),
    closes,
    volumes: view.map((bar) => (bar?.volume === null || bar?.volume === undefined ? null : bar.volume)),
    gaps: findGapRanges(view),
    ma: null, boll: null, macd: null, rsi: null,
  };
  if (active.has("MA")) model.ma = { 10: sma(closes, 10), 20: sma(closes, 20), 60: sma(closes, 60) };
  if (active.has("BOLL")) model.boll = boll(closes, 20, 2);
  if (active.has("MACD")) model.macd = macd(closes);
  if (active.has("RSI")) model.rsi = rsi(closes, 14);
  return model;
}

/** 十字光标读数：某根 K 线的 OHLC + 已启用指标值。 */
export function readoutFromModel(model, index) {
  const bar = model?.bars?.[index];
  if (!bar) return null;
  const prev = model.bars[index - 1];
  const at = (series) => (series ? series[index] ?? null : null);
  const changePct = prev && Number.isFinite(prev.close) && prev.close !== 0 && Number.isFinite(bar.close)
    ? ((bar.close - prev.close) / prev.close) * 100
    : null;
  return {
    date: bar.date,
    open: bar.open ?? null, high: bar.high ?? null, low: bar.low ?? null, close: bar.close ?? null,
    volume: bar.volume ?? null, changePct,
    ma: model.ma ? { 10: at(model.ma[10]), 20: at(model.ma[20]), 60: at(model.ma[60]) } : null,
    boll: model.boll ? { upper: at(model.boll.upper), mid: at(model.boll.mid), lower: at(model.boll.lower) } : null,
    macd: model.macd ? { dif: at(model.macd.dif), dea: at(model.macd.dea), hist: at(model.macd.hist) } : null,
    rsi: at(model.rsi),
  };
}

/** 图表的文字摘要，供 aria-label 使用。 */
export function describeKline(model) {
  const bars = model?.bars ?? [];
  if (!bars.length) return "K 线图：暂无数据";
  const closes = bars.map((bar) => bar.close).filter((value) => Number.isFinite(value));
  const last = bars.at(-1);
  const high = Math.max(...bars.map((bar) => bar.high).filter(Number.isFinite));
  const low = Math.min(...bars.map((bar) => bar.low).filter(Number.isFinite));
  return `K 线图：${bars[0].date} 至 ${last.date} 共 ${bars.length} 根，收盘 ${closes.at(-1)}，区间 ${low}–${high}`;
}

/** 主图/成交量/副图布局：副图数量决定各栅格高度，避免 MACD 与 RSI 重叠。 */
export function layoutFor(subCount) {
  if (subCount <= 0) return [{ top: 28, height: "60%" }, { top: "74%", height: "16%" }];
  if (subCount === 1) return [{ top: 28, height: "52%" }, { top: "68%", height: "14%" }, { top: "86%", height: "11%" }];
  return [{ top: 28, height: "44%" }, { top: "61%", height: "12%" }, { top: "76%", height: "10%" }, { top: "88%", height: "10%" }];
}

/**
 * @param {{bars: Array<{date:string,open:number,high:number,low:number,close:number,volume:number}>,
 *          indicators?: string[], days?: number|null, theme?: object, legendSelected?: object}} params
 */
export function buildKlineOption({ bars, indicators = ["MA"], days = null, theme = DEFAULT_CHART_THEME, legendSelected = null } = {}) {
  const model = buildIndicatorModel({ bars, indicators, days });
  const view = model.bars;
  const dates = model.dates;
  const series = [{
    name: "K线", type: "candlestick", data: buildCandles(view),
    itemStyle: { color: theme.up, color0: theme.down, borderColor: theme.up, borderColor0: theme.down },
    xAxisIndex: 0, yAxisIndex: 0,
  }];
  if (model.gaps.length) {
    series[0].markArea = {
      silent: true,
      itemStyle: { color: theme.gap },
      label: { color: theme.text, fontSize: 10, position: "insideTop" },
      data: model.gaps.map((gap) => [{ name: "缺口", xAxis: gap.from }, { xAxis: view[gap.toIndex + 1]?.date ?? gap.to }]),
    };
  }
  if (model.ma) {
    for (const window of [10, 20, 60]) {
      series.push({
        name: `MA${window}`, type: "line", data: model.ma[window], smooth: true, symbol: "none",
        lineStyle: { width: 1.2, color: theme[`ma${window}`] }, xAxisIndex: 0, yAxisIndex: 0,
      });
    }
  }
  if (model.boll) {
    for (const [key, color] of [["upper", theme.boll], ["mid", theme.ma10], ["lower", theme.boll]]) {
      series.push({
        name: `BOLL-${key}`, type: "line", data: model.boll[key], symbol: "none",
        lineStyle: { width: 1, color, type: key === "mid" ? "solid" : "dashed" }, xAxisIndex: 0, yAxisIndex: 0,
      });
    }
  }
  series.push({
    name: "成交量", type: "bar", data: model.volumes.map((value) => (value === null ? 0 : value)), xAxisIndex: 1, yAxisIndex: 1,
    itemStyle: {
      color: (params) => {
        const bar = view[params.dataIndex];
        return bar && bar.close >= bar.open ? theme.up : theme.down;
      },
      opacity: 0.55,
    },
  });
  const subSeries = [];
  if (model.macd) {
    subSeries.push({ name: "MACD", type: "bar", data: model.macd.hist, itemStyle: { color: (p) => (p.value >= 0 ? theme.up : theme.down) } });
    subSeries.push({ name: "MACD-DIF", type: "line", data: model.macd.dif, symbol: "none", lineStyle: { width: 1, color: theme.ma10 } });
    subSeries.push({ name: "MACD-DEA", type: "line", data: model.macd.dea, symbol: "none", lineStyle: { width: 1, color: theme.ma20 } });
  }
  if (model.rsi) {
    subSeries.push({ name: "RSI14", type: "line", data: model.rsi, symbol: "none", lineStyle: { width: 1.2, color: theme.ma20 } });
  }
  const layout = layoutFor(subSeries.length ? (model.macd && model.rsi ? 2 : 1) : 0);
  const grids = layout.map((box) => ({ left: 56, right: 16, ...box }));
  const xAxes = grids.map((_, index) => ({
    type: "category", data: dates, gridIndex: index,
    axisLabel: index === 0 ? { color: theme.text } : { show: false },
    axisLine: { lineStyle: { color: theme.grid } }, axisTick: { show: false },
  }));
  const rsiGrid = model.rsi ? (model.macd ? 3 : 2) : -1;
  const yAxes = grids.map((_, index) => ({
    scale: true, gridIndex: index,
    splitLine: index === 0 ? { lineStyle: { color: theme.grid } } : { show: false },
    axisLabel: index === 0 ? { color: theme.text } : { show: false },
    ...(index === rsiGrid ? { min: 0, max: 100 } : {}),
  }));
  subSeries.forEach((item) => {
    const gridIndex = 2 + (model.macd && model.rsi ? (item.name === "RSI14" ? 1 : 0) : 0);
    series.push({ ...item, xAxisIndex: gridIndex, yAxisIndex: gridIndex });
  });
  const names = series.map((item) => item.name);
  return {
    animation: false,
    backgroundColor: "transparent",
    textStyle: { color: theme.text },
    legend: {
      top: 0, left: 0, data: names, textStyle: { color: theme.text }, inactiveColor: theme.axis,
      ...(legendSelected ? { selected: legendSelected } : {}),
    },
    tooltip: { show: false },
    axisPointer: { link: [{ xAxisIndex: "all" }], label: { backgroundColor: theme.axis } },
    grid: grids, xAxis: xAxes, yAxis: yAxes, series,
    dataZoom: [{ type: "inside", xAxisIndex: grids.map((_, index) => index), start: 60, end: 100 }],
  };
}
