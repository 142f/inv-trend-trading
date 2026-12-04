/** 统一请求封装：超时、重试、错误归一化。所有页面只走这里，不直接 fetch。 */
import { API_BASE, REQUEST_RETRIES, REQUEST_TIMEOUT_MS } from "./constants.js";

export class HttpError extends Error {
  constructor(message, { status = 0, url = "", payload = null } = {}) {
    super(message);
    this.name = "HttpError";
    this.status = status;
    this.url = url;
    this.payload = payload;
  }
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function buildUrl(path, query) {
  const url = new URL(API_BASE + path, globalThis.location?.origin ?? "http://localhost");
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === "") continue;
      url.searchParams.set(key, String(value));
    }
  }
  return url.pathname + url.search;
}

/**
 * @param {string} path API 路径（不含 /api 前缀）
 * @param {{query?: object, retries?: number, timeoutMs?: number, fetchImpl?: Function, signal?: AbortSignal}} options
 */
export async function requestJson(path, options = {}) {
  const {
    query, retries = REQUEST_RETRIES, timeoutMs = REQUEST_TIMEOUT_MS,
    fetchImpl = globalThis.fetch, signal,
  } = options;
  const url = buildUrl(path, query);
  let lastError = null;
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const onAbort = () => controller.abort();
    if (signal) signal.addEventListener("abort", onAbort, { once: true });
    try {
      const response = await fetchImpl(url, {
        headers: { Accept: "application/json" },
        signal: controller.signal,
      });
      if (!response.ok) {
        const payload = await safeJson(response);
        // 4xx 是确定性失败，重试无意义
        if (response.status < 500) {
          throw new HttpError(`请求失败（HTTP ${response.status}）`, { status: response.status, url, payload });
        }
        lastError = new HttpError(`请求失败（HTTP ${response.status}）`, { status: response.status, url, payload });
      } else {
        return await response.json();
      }
    } catch (error) {
      if (error instanceof HttpError && error.status > 0 && error.status < 500) throw error;
      lastError = normalizeError(error, url);
    } finally {
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", onAbort);
    }
    if (attempt < retries) await sleep(150 * 2 ** attempt);
  }
  throw lastError ?? new HttpError("请求失败", { url });
}

async function safeJson(response) {
  try { return await response.json(); } catch { return null; }
}

export function normalizeError(error, url = "") {
  if (error instanceof HttpError) return error;
  if (error?.name === "AbortError") return new HttpError("请求超时，请稍后重试", { url });
  return new HttpError(error?.message ? String(error.message) : "网络异常", { url });
}

export const api = {
  meta: () => requestJson("/meta"),
  quotes: (query) => requestJson("/quotes", { query }),
  quote: (market, symbol) => requestJson(`/quotes/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`),
  kline: (market, symbol, query) => requestJson(`/kline/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`, { query }),
  indicators: (market, symbol) => requestJson(`/indicators/${encodeURIComponent(market)}/${encodeURIComponent(symbol)}`),
  search: (q, limit = 20) => requestJson("/search", { query: { q, limit } }),
};
