/** ECharts 挂载层：只负责生命周期、尺寸自适应与事件；配置与读数模型在 charts/kline-options.js（纯函数、可测）。 */
import { RESIZE_DEBOUNCE_MS } from "../core/constants.js";
import { buildIndicatorModel, buildKlineOption, describeKline } from "../charts/kline-options.js";
import { themeFromCss } from "../charts/chart-theme.js";
import { h } from "../core/dom.js";

export function loadECharts(src = "/app/vendor/echarts.min.js") {
  if (globalThis.echarts) return Promise.resolve(globalThis.echarts);
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = src;
    script.onload = () => (globalThis.echarts ? resolve(globalThis.echarts) : reject(new Error("ECharts 未就绪")));
    script.onerror = () => reject(new Error("ECharts 加载失败"));
    document.head.append(script);
  });
}

/** 运行时读取 tokens.css 的图表配色，保证主题切换后与页面一致。 */
export function readChartTheme() {
  const style = globalThis.getComputedStyle?.(document.documentElement);
  return themeFromCss((name) => style?.getPropertyValue?.(name) ?? "");
}

/**
 * 挂载图表。返回 { chart, model, update(next), destroy() }：
 * 同一容器内切换周期/指标只调用 update（复用实例），离开路由时由页面调用 destroy。
 */
export async function mountKlineChart(container, {
  bars, indicators, days, legendSelected = null, onPointer = null, onLegendChange = null,
} = {}) {
  if (!bars?.length) {
    container.replaceChildren(h("div", { class: "chart-fallback", text: "该标的暂无 K 线数据（数据源未覆盖或标的已停牌/退市）" }));
    return null;
  }
  try {
    const echarts = await loadECharts();
    const chart = echarts.init(container, null, { renderer: "canvas" });
    container.setAttribute("role", "img");
    let model = null;
    const apply = ({ bars: nextBars, indicators: nextIndicators, days: nextDays, legendSelected: nextSelected = legendSelected }) => {
      model = buildIndicatorModel({ bars: nextBars, indicators: nextIndicators, days: nextDays });
      container.setAttribute("aria-label", describeKline(model));
      chart.setOption(buildKlineOption({
        bars: nextBars, indicators: nextIndicators, days: nextDays, theme: readChartTheme(), legendSelected: nextSelected,
      }), true);
    };
    apply({ bars, indicators, days });
    chart.on?.("updateAxisPointer", (event) => {
      const info = event.axesInfo?.find((axis) => axis.axisDim === "x");
      if (info && Number.isInteger(info.value)) onPointer?.(info.value);
    });
    chart.on?.("legendselectchanged", (event) => onLegendChange?.(event.selected ?? {}));
    // 尺寸自适应：ResizeObserver 优先，150ms 防抖；无 ResizeObserver 时退回 window resize
    let timer = 0;
    const resize = () => { clearTimeout(timer); timer = setTimeout(() => chart.resize(), RESIZE_DEBOUNCE_MS); };
    const observer = typeof globalThis.ResizeObserver === "function" ? new globalThis.ResizeObserver(resize) : null;
    observer?.observe(container);
    if (!observer) globalThis.addEventListener("resize", resize);
    return {
      chart,
      get model() { return model; },
      update: (next) => apply(next),
      destroy: () => {
        clearTimeout(timer);
        observer?.disconnect();
        if (!observer) globalThis.removeEventListener("resize", resize);
        chart.dispose();
      },
    };
  } catch (error) {
    container.replaceChildren(h("div", { class: "chart-fallback", text: "图表不可用：" + error.message }));
    return null;
  }
}
