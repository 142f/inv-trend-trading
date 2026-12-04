/** 顶部导航：品牌、路由导航、搜索、主题切换。 */
import { ROUTES, STORAGE_KEYS } from "../core/constants.js";
import { h } from "../core/dom.js";
import { readPref, writePref } from "../core/prefs.js";
import { renderSearchBox } from "./search-box.js";

const NAV = [
  { href: ROUTES.OVERVIEW, label: "行情总览" },
  { href: ROUTES.WATCHLIST, label: "自选股" },
  { href: ROUTES.SEARCH, label: "搜索" },
];

export function renderHeader({ current, onSearch, onSelect, onToggleTheme, onHelp, theme }) {
  const nav = h("nav", { class: "app-header__nav", "aria-label": "主导航" },
    ...NAV.map((item) => h("a", {
      class: "nav-link", href: item.href, text: item.label,
      "aria-current": current?.startsWith(item.href) ? "page" : null,
    })),
  );
  const search = renderSearchBox({ onQuery: onSearch, onSelect });
  const themeButton = h("button", {
    class: "btn btn--ghost", type: "button", title: "切换深浅色",
    "aria-label": theme === "dark" ? "切换到浅色模式" : "切换到深色模式",
    onclick: () => onToggleTheme?.(),
  }, theme === "dark" ? "☾ 深色" : "☀ 浅色");

  const helpButton = h("button", {
    class: "btn btn--ghost", type: "button", title: "快捷键（?）", "aria-label": "快捷键帮助", text: "?",
    onclick: () => onHelp?.(),
  });

  return h("header", { class: "app-header", role: "banner" },
    h("div", { class: "app-header__brand", text: "行情终端" }),
    nav,
    h("div", { class: "app-header__aside" }, search.root, helpButton, themeButton),
  );
}

/** 主题读取优先级：新键 → 旧键 → dark；非法值一律回落 dark。 */
export function readTheme(storage) {
  const stored = readPref("app", "theme", null, storage);
  if (stored === "light" || stored === "dark") return stored;
  try { return storage?.getItem?.(STORAGE_KEYS.THEME) === "light" ? "light" : "dark"; } catch { return "dark"; }
}

export function applyTheme(theme, storage) {
  const next = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  writePref("app", "theme", next, storage);
  return next;
}
