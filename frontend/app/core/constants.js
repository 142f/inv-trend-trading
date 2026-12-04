/** 全局常量：唯一真源，禁止在各页面重复字面量。 */
export const API_BASE = "/api";
export const ROUTES = Object.freeze({
  OVERVIEW: "#/overview",
  DETAIL: "#/stock",
  KLINE: "#/kline",
  WATCHLIST: "#/watchlist",
  SEARCH: "#/search",
});
export const MARKETS = Object.freeze({
  A: { key: "A", label: "A 股", tz: "Asia/Shanghai", currency: "CNY" },
  HK: { key: "HK", label: "港股", tz: "Asia/Hong_Kong", currency: "HKD" },
  US: { key: "US", label: "美股", tz: "America/New_York", currency: "USD" },
});
export const MARKET_ORDER = Object.freeze(["A", "HK", "US"]);
export const PERIODS = Object.freeze([
  { key: "1M", label: "1月", days: 21 },
  { key: "3M", label: "3月", days: 63 },
  { key: "6M", label: "6月", days: 126 },
  { key: "1Y", label: "1年", days: 252 },
  { key: "ALL", label: "全部", days: null },
]);
export const INDICATORS = Object.freeze([
  { key: "MA", label: "均线" },
  { key: "BOLL", label: "布林带" },
  { key: "MACD", label: "MACD" },
  { key: "RSI", label: "RSI" },
]);
export const STORAGE_KEYS = Object.freeze({
  WATCHLIST: "inv.watchlist.v1",
  THEME: "inv.theme.v1",
});
/** 视图状态持久化键前缀：行情终端:<版本>:<页面>:<项>。 */
export const PREF_PREFIX = "行情终端:v2";
/** 所有绝对时间统一按此时区展示，并显式标注偏移。 */
export const DISPLAY_TIMEZONE = "Asia/Shanghai";
export const DISPLAY_TIMEZONE_LABEL = "UTC+8";
/** 相对强弱的默认基准指数（按市场），缺失时回退到该市场首个指数。 */
export const BENCHMARKS = Object.freeze({ A: "SH000001", HK: "HSI", US: "GSPC" });
export const DEFAULT_GROUP = "默认分组";
export const SCORE_SEGMENTS = 6;
export const QUOTE_LIMIT = 500;
export const KLINE_LIMIT = 400;
export const REQUEST_TIMEOUT_MS = 12000;
export const REQUEST_RETRIES = 2;
export const NULL_TEXT = "—";
export const SEARCH_DEBOUNCE_MS = 200;
export const RESIZE_DEBOUNCE_MS = 150;
