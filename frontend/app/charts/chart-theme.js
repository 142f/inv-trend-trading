/** 图表配色：运行时从 tokens.css 读取（单一真源）；此默认值仅供无 DOM 的测试环境。 */
export const DEFAULT_CHART_THEME = Object.freeze({
  up: "#e5484d", down: "#12a150", flat: "#8b98a9",
  grid: "rgba(128,140,160,.18)", axis: "#6b7a91", text: "#9aa8bd",
  ma10: "#4c8dff", ma20: "#f5a524", ma60: "#a855f7", boll: "#8b98a9",
  gap: "rgba(245,165,36,.16)", tooltipBg: "rgba(18,23,34,.94)", tooltipText: "#e8eef7",
});

const TOKEN_MAP = Object.freeze({
  up: "--up", down: "--down", flat: "--flat", grid: "--chart-grid", axis: "--chart-axis", text: "--chart-text",
  ma10: "--ma10", ma20: "--ma20", ma60: "--ma60", boll: "--chart-boll", gap: "--chart-gap",
  tooltipBg: "--tooltip-bg", tooltipText: "--tooltip-text",
});

/** @param {(name: string) => string} read 读取 CSS 变量值的函数 */
export function themeFromCss(read, fallback = DEFAULT_CHART_THEME) {
  const theme = {};
  for (const [key, token] of Object.entries(TOKEN_MAP)) {
    const value = String(read?.(token) ?? "").trim();
    theme[key] = value || fallback[key];
  }
  return theme;
}
