/** 视图状态持久化：键为 行情终端:<版本>:<页面>:<项>，值用 JSON 序列化；读写失败一律回落默认值。 */
import { PREF_PREFIX } from "./constants.js";

export function prefKey(page, item) {
  return `${PREF_PREFIX}:${page}:${item}`;
}

export function readPref(page, item, fallback = null, storage = globalThis.localStorage) {
  try {
    const raw = storage?.getItem?.(prefKey(page, item));
    if (raw === null || raw === undefined) return fallback;
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function writePref(page, item, value, storage = globalThis.localStorage) {
  try {
    storage?.setItem?.(prefKey(page, item), JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
