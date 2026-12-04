/** 自选股动作封装：组件不直接触碰 storage，集中在此便于测试与替换。 */
import { STORAGE_KEYS } from "./constants.js";
import { readWatchlist, toggleWatchlist, writeWatchlist } from "./watchlist.js";

export function isInWatchlist(list, market, symbol) {
  const key = String(market).toUpperCase() + ":" + String(symbol).toUpperCase();
  return (list ?? []).some((item) => (item.market + ":" + item.symbol) === key);
}

export function toggleAndPersist(list, entry, storage = globalThis.localStorage) {
  const next = toggleWatchlist(list ?? [], entry);
  writeWatchlist(storage, next);
  return next;
}

export function loadWatchlist(storage = globalThis.localStorage) {
  return readWatchlist(storage);
}

export const WATCHLIST_STORAGE_KEY = STORAGE_KEYS.WATCHLIST;
