/** 页面：K 线 / 技术指标。L1 图表与十字读数 → L2 周期/指标开关 → L3 口径与缺口说明。 */
import { INDICATORS, KLINE_LIMIT, PERIODS } from "../core/constants.js";
import { api } from "../core/http.js";
import { markEnd, markStart } from "../core/perf.js";
import { readPref, writePref } from "../core/prefs.js";
import { replaceQuery } from "../core/router.js";
import { formatPercent, formatPrice, formatVolume, marketLabel, trendArrow, trendClass } from "../core/format.js";
import { h, setChildren } from "../core/dom.js";
import { readoutFromModel } from "../charts/kline-options.js";
import { mountKlineChart } from "../components/kline-chart.js";
import { renderErrorBox } from "../components/states.js";

function readoutItem(label, value, formatter = formatPrice) {
  return h("span", { class: "readout__item" }, h("span", { class: "muted", text: label }), h("span", { class: "num", text: formatter(value) }));
}

function syncSeg(seg, activeKeys) {
  for (const button of seg.children) {
    button.setAttribute("aria-pressed", activeKeys.includes(button.getAttribute("data-key")) ? "true" : "false");
  }
}

const validPeriod = (key) => PERIODS.some((period) => period.key === key);
const validIndicators = (list) => (Array.isArray(list) ? list : []).filter((key) => INDICATORS.some((indicator) => indicator.key === key));

export async function renderKline(mount, { params, chartState, setChartState, query = {}, registerCleanup, announce }) {
  const page = h("div", { class: "page page--kline" });
  mount.replaceChildren(page);
  // 视图状态优先级：链接 query > 本地偏好 > 内存态 > 默认值。
  const periodPref = readPref("kline", "period", chartState?.period ?? "6M");
  const indicatorsPref = readPref("kline", "indicators", chartState?.indicators ?? ["MA"]);
  const periodQuery = validPeriod(query.period) ? query.period : null;
  const indicatorsQuery = typeof query.ind === "string" ? validIndicators(query.ind.split(",")) : [];
  const state = {
    period: periodQuery ?? (validPeriod(periodPref) ? periodPref : "6M"),
    indicators: indicatorsQuery.length ? indicatorsQuery : (validIndicators(indicatorsPref).length ? validIndicators(indicatorsPref) : ["MA"]),
  };
  const storedLegend = readPref("kline", "legend", {});
  let legendSelected = storedLegend && typeof storedLegend === "object" && !Array.isArray(storedLegend) ? storedLegend : {};

  const chartHost = h("div", { class: "chart" });
  const summary = h("div", { class: "muted" });
  const readout = h("div", { class: "readout" });
  const gapNote = h("div", { class: "muted" });

  const periodSeg = h("div", { class: "seg", role: "group", "aria-label": "周期" },
    ...PERIODS.map((period) => h("button", {
      type: "button", text: period.label, "data-key": period.key,
      "aria-pressed": state.period === period.key ? "true" : "false",
      onclick: () => { state.period = period.key; syncSeg(periodSeg, [period.key]); load(); },
    })));
  const indicatorSeg = h("div", { class: "seg", role: "group", "aria-label": "指标" },
    ...INDICATORS.map((indicator) => h("button", {
      type: "button", text: indicator.label, "data-key": indicator.key,
      "aria-pressed": state.indicators.includes(indicator.key) ? "true" : "false",
      onclick: () => {
        const has = state.indicators.includes(indicator.key);
        state.indicators = has ? state.indicators.filter((key) => key !== indicator.key) : [...state.indicators, indicator.key];
        syncSeg(indicatorSeg, state.indicators);
        load();
      },
    })));

  page.append(h("section", { class: "card" },
    h("div", { class: "card__title" },
      h("h1", { text: `${params.symbol} · ${marketLabel(params.market)} K 线` }),
      h("span", { class: "card__actions" }, periodSeg, indicatorSeg),
    ),
    summary,
    readout,
    chartHost,
    gapNote,
  ));

  let chartHandle = null;
  // 离开路由时销毁图表实例，避免 canvas 与监听器泄漏
  registerCleanup?.(() => { chartHandle?.destroy?.(); chartHandle = null; });
  const paintReadout = (index) => {
    const data = chartHandle?.model ? readoutFromModel(chartHandle.model, index) : null;
    if (!data) {
      readout.replaceChildren(h("span", { class: "muted", text: "移动鼠标或触摸图表，查看当根 K 线的 OHLC 与指标值" }));
      return;
    }
    setChildren(readout,
      h("span", { class: "readout__date", text: data.date }),
      readoutItem("开", data.open), readoutItem("高", data.high), readoutItem("低", data.low), readoutItem("收", data.close),
      h("span", { class: `num readout__item ${trendClass(data.changePct)}`, text: `${trendArrow(data.changePct)} ${formatPercent(data.changePct)}` }),
      readoutItem("量", data.volume, formatVolume),
      data.ma ? readoutItem("MA10", data.ma[10]) : null,
      data.ma ? readoutItem("MA20", data.ma[20]) : null,
      data.ma ? readoutItem("MA60", data.ma[60]) : null,
      data.boll ? readoutItem("BOLL上", data.boll.upper) : null,
      data.boll ? readoutItem("BOLL中", data.boll.mid) : null,
      data.boll ? readoutItem("BOLL下", data.boll.lower) : null,
      data.macd ? readoutItem("DIF", data.macd.dif) : null,
      data.macd ? readoutItem("DEA", data.macd.dea) : null,
      data.macd ? readoutItem("MACD", data.macd.hist) : null,
      data.rsi !== null ? readoutItem("RSI14", data.rsi) : null,
    );
  };
  const onLegendChange = (selected) => {
    legendSelected = selected;
    writePref("kline", "legend", selected);
  };

  async function load() {
    setChartState?.({ period: state.period, indicators: [...state.indicators] });
    writePref("kline", "period", state.period);
    writePref("kline", "indicators", state.indicators);
    replaceQuery({ period: state.period, ind: state.indicators.join(",") });
    summary.textContent = "加载中…";
    gapNote.textContent = "";
    const startedAt = markStart("kline:load");
    try {
      const days = PERIODS.find((period) => period.key === state.period)?.days ?? null;
      const payload = await api.kline(params.market, params.symbol, { limit: KLINE_LIMIT });
      const bars = payload.bars ?? [];
      summary.textContent = `${payload.adjust ?? "复权口径未知"} · 共 ${bars.length} 根 · 源 ${payload.source ?? "未知"} · 最新 ${bars.at(-1)?.date ?? "—"}`;
      const next = { bars, indicators: state.indicators, days, legendSelected };
      if (!bars.length) {
        chartHandle?.destroy?.();
        chartHandle = await mountKlineChart(chartHost, { bars });
      } else if (chartHandle?.update) {
        // 复用实例：周期/指标切换只重设 option，不重新 init
        chartHandle.update(next);
      } else {
        chartHandle?.destroy?.();
        chartHandle = await mountKlineChart(chartHost, { ...next, onPointer: paintReadout, onLegendChange });
      }
      markEnd("kline:load", startedAt);
      // 读数下标必须相对「按周期切片后」的模型，否则默认周期下取不到最后一根
      paintReadout(chartHandle?.model ? chartHandle.model.bars.length - 1 : -1);
      const gaps = chartHandle?.model?.gaps ?? [];
      gapNote.textContent = gaps.length
        ? `背景色带标注 ${gaps.length} 处数据缺口（OHLC 缺失区间）：${gaps.map((gap) => `${gap.from}→${gap.to}`).join("、")}`
        : "";
      announce?.(`K 线已加载，共 ${bars.length} 根`);
    } catch (error) {
      markEnd("kline:load", startedAt);
      chartHandle?.destroy?.();
      chartHandle = null;
      chartHost.replaceChildren(renderErrorBox(error.message, { title: "K 线加载失败", onRetry: load }));
      summary.textContent = "加载失败：" + error.message;
      paintReadout(-1);
      announce?.(`K 线加载失败：${error.message}`);
    }
  }
  await load();
}
