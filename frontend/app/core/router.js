/** 基于 hash 的轻量路由：解析、匹配、订阅，无第三方依赖。 */
export function parseHash(hash = "") {
  const raw = String(hash || "").replace(/^#/, "");
  const [pathPart, searchPart = ""] = raw.split("?");
  const segments = pathPart.split("/").filter(Boolean).map(decodeURIComponent);
  return { segments, query: Object.fromEntries(new URLSearchParams(searchPart)) };
}

/**
 * 路由表：{ name, pattern: string[] }，pattern 中 ":x" 为参数位。
 * @returns {{name: string, params: object}|null}
 */
export function matchRoute(segments, table) {
  for (const route of table) {
    if (route.pattern.length !== segments.length) continue;
    const params = {};
    let ok = true;
    for (let i = 0; i < route.pattern.length; i += 1) {
      const part = route.pattern[i];
      if (part.startsWith(":")) params[part.slice(1)] = segments[i];
      else if (part !== segments[i]) { ok = false; break; }
    }
    if (ok) return { name: route.name, params };
  }
  return null;
}

export function toHash(name, params = {}, query = {}) {
  const routes = {
    overview: ["overview"], detail: ["stock", params.market, params.symbol],
    kline: ["kline", params.market, params.symbol], watchlist: ["watchlist"], search: ["search"],
  };
  const base = (routes[name] ?? ["overview"]).filter(Boolean).join("/");
  const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== "" && v !== null)).toString();
  return `#/${base}${qs ? `?${qs}` : ""}`;
}

/** 把视图状态同步到 hash query（不触发 hashchange，复制链接即可还原视图）。 */
export function replaceQuery(updates, win = globalThis) {
  const { segments, query } = parseHash(win.location?.hash ?? "");
  const merged = { ...query };
  for (const [key, value] of Object.entries(updates ?? {})) {
    if (value === undefined || value === null || value === "") delete merged[key];
    else merged[key] = String(value);
  }
  const qs = new URLSearchParams(merged).toString();
  const next = `#/${segments.join("/")}${qs ? `?${qs}` : ""}`;
  win.history?.replaceState?.(null, "", next);
  return next;
}

export const ROUTE_TABLE = Object.freeze([
  { name: "overview", pattern: ["overview"] },
  { name: "detail", pattern: ["stock", ":market", ":symbol"] },
  { name: "kline", pattern: ["kline", ":market", ":symbol"] },
  { name: "watchlist", pattern: ["watchlist"] },
  { name: "search", pattern: ["search"] },
]);

export function createRouter({ mount, routes = ROUTE_TABLE, win = globalThis }) {
  let current = null;
  const resolve = () => {
    const { segments, query } = parseHash(win.location.hash);
    const matched = matchRoute(segments.length ? segments : ["overview"], routes) ?? { name: "overview", params: {} };
    current = { ...matched, query };
    mount(current);
    return current;
  };
  win.addEventListener("hashchange", resolve);
  resolve();
  return { resolve, getCurrent: () => current };
}
