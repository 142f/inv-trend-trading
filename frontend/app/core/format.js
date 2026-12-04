/** 展示格式化：NULL 一律渲染为占位符，绝不补零/造值。 */
import { DISPLAY_TIMEZONE, DISPLAY_TIMEZONE_LABEL, MARKETS, NULL_TEXT } from "./constants.js";

export function isNullish(value) {
  return value === null || value === undefined || (typeof value === "number" && Number.isNaN(value));
}

export function formatNumber(value, digits = 2) {
  if (isNullish(value)) return NULL_TEXT;
  const num = Number(value);
  if (!Number.isFinite(num)) return NULL_TEXT;
  return num.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function formatPrice(value, digits = 2) {
  return formatNumber(value, digits);
}

export function formatPercent(value, digits = 2) {
  if (isNullish(value)) return NULL_TEXT;
  const num = Number(value);
  if (!Number.isFinite(num)) return NULL_TEXT;
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(digits)}%`;
}

export function formatSigned(value, digits = 2) {
  if (isNullish(value)) return NULL_TEXT;
  const num = Number(value);
  if (!Number.isFinite(num)) return NULL_TEXT;
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(digits)}`;
}

/** 百分点差（相对强弱）：带 pp 单位，NULL 不补零。 */
export function formatPoints(value, digits = 2) {
  if (isNullish(value)) return NULL_TEXT;
  const num = Number(value);
  if (!Number.isFinite(num)) return NULL_TEXT;
  return `${num > 0 ? "+" : ""}${num.toFixed(digits)} pp`;
}

const VOLUME_UNITS = [
  { limit: 1e12, suffix: "万亿" },
  { limit: 1e8, suffix: "亿" },
  { limit: 1e4, suffix: "万" },
];

export function formatVolume(value) {
  if (isNullish(value)) return NULL_TEXT;
  const num = Number(value);
  if (!Number.isFinite(num)) return NULL_TEXT;
  const abs = Math.abs(num);
  for (const unit of VOLUME_UNITS) {
    if (abs >= unit.limit) return `${(num / unit.limit).toFixed(2)}${unit.suffix}`;
  }
  return String(Math.round(num));
}

/** 涨跌方向 class，供 .up/.down/.flat 使用。 */
export function trendClass(value) {
  if (isNullish(value)) return "flat";
  const num = Number(value);
  if (!Number.isFinite(num) || num === 0) return "flat";
  return num > 0 ? "up" : "down";
}

/** 涨跌方向符号：颜色永远伴随符号，不作为唯一编码。 */
export function trendArrow(value) {
  const cls = trendClass(value);
  return cls === "up" ? "▲" : cls === "down" ? "▼" : "–";
}

/** 今日振幅 = (最高 − 最低) / 昨收；任一缺失或昨收非正即 NULL，不猜测。 */
export function formatAmplitudePct(high, low, prevClose, digits = 2) {
  if (isNullish(high) || isNullish(low) || isNullish(prevClose)) return NULL_TEXT;
  const h = Number(high), l = Number(low), p = Number(prevClose);
  if (!Number.isFinite(h) || !Number.isFinite(l) || !Number.isFinite(p) || p <= 0) return NULL_TEXT;
  return `${(((h - l) / p) * 100).toFixed(digits)}%`;
}

/** 相对强弱 = 标的涨跌幅 − 基准涨跌幅（同快照同日）；任一缺失返回 null。 */
export function relativeStrength(rowPct, benchPct) {
  if (isNullish(rowPct) || isNullish(benchPct)) return null;
  const a = Number(rowPct), b = Number(benchPct);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return a - b;
}

/** 按 price_digits 取小数位；非法值回落到 2 位。 */
export function priceDigits(row) {
  const raw = row?.price_digits;
  if (raw === null || raw === undefined || raw === "") return 2;
  const digits = Number(raw);
  return Number.isInteger(digits) && digits >= 0 && digits <= 6 ? digits : 2;
}

export function formatDate(value) {
  if (!value) return NULL_TEXT;
  return String(value).slice(0, 10);
}

/** 相对时间：更新时间标识用，输入 ISO 字符串。 */
export function formatRelativeTime(iso, now = Date.now()) {
  if (!iso) return NULL_TEXT;
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return NULL_TEXT;
  const diff = Math.max(0, now - ts);
  const minute = 60_000, hour = 60 * minute, day = 24 * hour;
  if (diff < minute) return "刚刚";
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`;
  if (diff < 30 * day) return `${Math.floor(diff / day)} 天前`;
  return formatDate(iso);
}

/** ISO → "YYYY-MM-DD HH:mm (UTC+8)"：全站绝对时间统一 Asia/Shanghai 并标注偏移。 */
export function formatDateTime(iso) {
  if (!iso) return NULL_TEXT;
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return NULL_TEXT;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: DISPLAY_TIMEZONE, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(ts));
  const get = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")} (${DISPLAY_TIMEZONE_LABEL})`;
}

/** 把命中片段切成 [{text, hit}]，供搜索结果高亮（不拼 HTML）。 */
export function highlightParts(text, query) {
  const source = String(text ?? "");
  const needle = String(query ?? "").trim();
  if (!needle) return [{ text: source, hit: false }];
  const haystack = source.toUpperCase();
  const target = needle.toUpperCase();
  const parts = [];
  let index = 0;
  while (index < source.length) {
    const found = haystack.indexOf(target, index);
    if (found === -1) { parts.push({ text: source.slice(index), hit: false }); break; }
    if (found > index) parts.push({ text: source.slice(index, found), hit: false });
    parts.push({ text: source.slice(found, found + needle.length), hit: true });
    index = found + needle.length;
  }
  return parts.length ? parts : [{ text: source, hit: false }];
}

export function marketLabel(market) {
  return MARKETS[market]?.label ?? market ?? NULL_TEXT;
}

export function currencyOf(market) {
  return MARKETS[market]?.currency ?? NULL_TEXT;
}
