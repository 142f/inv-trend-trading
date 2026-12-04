/** 自选股：localStorage 持久化 + 去重 + 上限保护 + 分组/排序（纯逻辑，可单测）。 */
import { DEFAULT_GROUP, PREF_PREFIX, STORAGE_KEYS } from "./constants.js";

export const WATCHLIST_LIMIT = 200;
/** 新键（带版本前缀）；读取时兼容旧键 inv.watchlist.v1，迁移后不再写旧键。 */
export const WATCHLIST_KEY = `${PREF_PREFIX}:watchlist:items`;
const LEGACY_WATCHLIST_KEY = STORAGE_KEYS.WATCHLIST;

export function normalizeSymbol(entry) {
  if (!entry || typeof entry !== "object") return null;
  const market = String(entry.market ?? "").toUpperCase();
  const symbol = String(entry.symbol ?? "").trim().toUpperCase();
  if (!market || !symbol) return null;
  const group = String(entry.group ?? "").trim() || DEFAULT_GROUP;
  return { market, symbol, name: entry.name ?? null, group };
}

export function listKey(entry) {
  return `${entry.market}:${entry.symbol}`;
}

export function addToWatchlist(list, entry, limit = WATCHLIST_LIMIT) {
  const normalized = normalizeSymbol(entry);
  if (!normalized) return list;
  const exists = list.some((item) => listKey(item) === listKey(normalized));
  if (exists) return list;
  if (list.length >= limit) return list;
  return [...list, normalized];
}

export function removeFromWatchlist(list, market, symbol) {
  const target = listKey({ market: String(market).toUpperCase(), symbol: String(symbol).toUpperCase() });
  return list.filter((item) => listKey(item) !== target);
}

/** 批量删除：keys 为 ["US:AAPL", ...]。 */
export function removeMany(list, keys) {
  const wanted = new Set((keys ?? []).map((key) => String(key).toUpperCase()));
  return list.filter((item) => !wanted.has(listKey(item).toUpperCase()));
}

export function toggleWatchlist(list, entry) {
  const normalized = normalizeSymbol(entry);
  if (!normalized) return list;
  const exists = list.some((item) => listKey(item) === listKey(normalized));
  return exists ? removeFromWatchlist(list, normalized.market, normalized.symbol) : addToWatchlist(list, normalized);
}

/** 改分组：空分组名回落到默认分组。 */
export function setGroup(list, market, symbol, group) {
  const target = listKey({ market: String(market).toUpperCase(), symbol: String(symbol).toUpperCase() });
  const next = String(group ?? "").trim() || DEFAULT_GROUP;
  return list.map((item) => (listKey(item) === target ? { ...item, group: next } : item));
}

/** 拖拽/按钮排序：越界或原地不动时原样返回。 */
export function moveItem(list, from, to) {
  if (!Number.isInteger(from) || !Number.isInteger(to)) return list;
  if (from < 0 || from >= list.length || to < 0 || to >= list.length || from === to) return list;
  const next = list.slice();
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/** 分组名列表（按首次出现顺序，必含默认分组）。 */
export function groupNames(list) {
  const names = [DEFAULT_GROUP];
  for (const item of list ?? []) {
    const group = item?.group || DEFAULT_GROUP;
    if (!names.includes(group)) names.push(group);
  }
  return names;
}

export function readWatchlist(storage) {
  try {
    const raw = storage?.getItem?.(WATCHLIST_KEY) ?? storage?.getItem?.(LEGACY_WATCHLIST_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.map(normalizeSymbol).filter(Boolean);
  } catch {
    return [];
  }
}

export function writeWatchlist(storage, list) {
  try {
    storage?.setItem?.(WATCHLIST_KEY, JSON.stringify(list));
    return true;
  } catch {
    return false;
  }
}
