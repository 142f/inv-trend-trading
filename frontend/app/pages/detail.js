/** 页面：个股详情。L1 报价头（结论）→ L2 关键指标 / 指标体系（依据）→ L3 数据缺口与走势（明细）。 */
import { NULL_TEXT } from "../core/constants.js";
import { api } from "../core/http.js";
import { currencyOf, formatDateTime, formatPercent, formatPrice, formatSigned, marketLabel, priceDigits, trendArrow, trendClass } from "../core/format.js";
import { h } from "../core/dom.js";
import { rangePosition } from "../charts/sparkline.js";
import { renderDataStrip } from "../components/data-strip.js";
import { renderIndicatorSection } from "../components/indicator-groups.js";
import { renderSparkline } from "../components/sparkline.js";
import { renderErrorBox } from "../components/states.js";
import { isInWatchlist, toggleAndPersist } from "../core/watchlist-actions.js";

function statGrid(stats) {
  return h("div", { class: "stat-grid" }, ...stats.map((stat) => h("div", { class: "stat" },
    h("span", { class: "stat__label", text: stat.label }),
    h("span", { class: `stat__value num ${stat.cls ?? ""}`.trim(), text: stat.value ?? NULL_TEXT }),
  )));
}

function rangeBlock(range, digits) {
  return h("div", { class: "range" },
    h("div", { class: "range__head" },
      h("span", { text: "52 周位置" }),
      h("span", { class: "num", text: range ? `${range.position.toFixed(1)}%` : NULL_TEXT }),
    ),
    h("div", {
      class: "range__track", role: "meter", "aria-label": "52 周位置",
      "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": range ? Math.round(range.position) : null,
    }, h("i", { class: "range__cursor", style: `left:${range ? range.position.toFixed(1) : 0}%` })),
    h("div", { class: "range__labels muted" },
      h("span", { text: range ? `低 ${formatPrice(range.low, digits)}` : `低 ${NULL_TEXT}` }),
      h("span", { text: range ? `高 ${formatPrice(range.high, digits)}` : `高 ${NULL_TEXT}` }),
    ),
  );
}

function trendCaption(closes) {
  const valid = (closes ?? []).filter((value) => Number.isFinite(Number(value)));
  if (valid.length < 2) return `近 60 日：${NULL_TEXT}`;
  const diff = valid.at(-1) - valid[0];
  const word = diff > 0 ? "上行" : diff < 0 ? "下行" : "持平";
  return `近 60 日${word}（首 ${formatPrice(valid[0])} → 末 ${formatPrice(valid.at(-1))}）`;
}

export async function renderDetail(mount, { params, meta, watchlist, setWatchlist, announce }) {
  const page = h("div", { class: "page page--detail" });
  mount.replaceChildren(page);
  const { market, symbol } = params;
  // 三路请求并行：任一失败只影响对应区块，失败处显性报错而不静默留空。
  const [quoteResult, indicatorResult, klineResult] = await Promise.allSettled([
    api.quote(market, symbol),
    api.indicators(market, symbol),
    api.kline(market, symbol, { limit: 252 }),
  ]);
  if (quoteResult.status === "rejected") {
    page.append(renderErrorBox(quoteResult.reason.message, { title: `标的 ${symbol} 加载失败` }));
    return;
  }
  const payload = quoteResult.value;
  const q = payload.quote ?? {};
  const digits = priceDigits(q);
  const cls = trendClass(q.change_pct);
  const kline = klineResult.status === "fulfilled" ? klineResult.value : null;
  const bars = kline?.bars ?? [];

  let currentWatchlist = watchlist ?? [];
  const watchButton = h("button", { class: "btn", type: "button" });
  const paintWatch = () => {
    const active = isInWatchlist(currentWatchlist, market, symbol);
    watchButton.textContent = active ? "★ 已自选" : "☆ 加自选";
    watchButton.setAttribute("aria-pressed", active ? "true" : "false");
  };
  watchButton.addEventListener("click", () => {
    currentWatchlist = toggleAndPersist(currentWatchlist, { market, symbol, name: q.name ?? null });
    setWatchlist?.(currentWatchlist);
    paintWatch();
  });
  paintWatch();

  page.append(h("section", { class: "card quote-head" },
    h("div", { class: "quote-head__main" },
      h("div", { class: "quote-head__title" },
        h("h1", { text: q.name ?? symbol }),
        h("span", { class: "badge", title: `${marketLabel(market)} · ${currencyOf(market)}`, text: marketLabel(market) }),
        q.industry ? h("span", { class: "chip", text: q.industry }) : null,
      ),
      h("div", { class: "muted", text: `${symbol} · 交易日 ${q.as_of ?? NULL_TEXT} · 计价 ${q.currency ?? currencyOf(market)} · 精度 ${digits} 位` }),
      h("div", { class: "quote-head__price" },
        h("span", { class: `num ${cls} quote-head__last`, text: formatPrice(q.close, digits) }),
        h("span", { class: `num ${cls}`, text: `${trendArrow(q.change_pct)} ${formatSigned(q.change, digits)}` }),
        h("span", { class: `num ${cls}`, text: formatPercent(q.change_pct) }),
      ),
    ),
    h("div", { class: "card__actions" },
      watchButton,
      h("a", { class: "btn", href: `#/kline/${market}/${encodeURIComponent(symbol)}`, text: "K 线图" }),
      h("a", { class: "btn btn--ghost", href: "#/overview", text: "返回总览" }),
    ),
  ));

  page.append(renderDataStrip(meta, {
    source: payload.source ?? null,
    adjust: kline?.adjust ?? null,
    asOf: q.as_of ?? null,
  }));

  const closes = payload.recent_closes ?? [];
  const statsCard = h("section", { class: "card" },
    h("div", { class: "card__title" }, h("h2", { text: "关键指标" }), h("span", { class: "chip", text: payload.source ?? "来源未知" })),
    statGrid(payload.stats ?? []),
  );
  if (kline) {
    statsCard.append(rangeBlock(rangePosition(bars.map((bar) => bar.close), bars.map((bar) => bar.high), bars.map((bar) => bar.low)), digits));
  } else {
    statsCard.append(renderErrorBox(klineResult.reason.message, { title: "K 线数据加载失败（52 周位置与复权口径不可用）" }));
  }
  statsCard.append(h("div", { class: "spark-wide" },
    h("span", { class: "muted", text: trendCaption(closes) }),
    renderSparkline(closes, { width: 320, height: 72, label: "近 60 日收盘走势" }),
  ));
  page.append(statsCard);

  if (indicatorResult.status === "fulfilled") {
    page.append(renderIndicatorSection(indicatorResult.value));
  } else {
    page.append(h("section", { class: "card" },
      h("div", { class: "card__title" }, h("h2", { text: "指标体系" })),
      renderErrorBox(indicatorResult.reason.message, { title: "指标加载失败" }),
    ));
  }

  if (payload.data_gaps?.length) {
    page.append(h("section", { class: "card" },
      h("div", { class: "card__title" }, h("h2", { text: "数据缺口（按源如实标注）" })),
      h("ul", { class: "gap-list" }, ...payload.data_gaps.map((gap) => h("li", { text: gap }))),
      h("p", { class: "muted", text: "缺口为字段级说明，快照未给出对应日期，无法定位到 K 线具体位置。" }),
    ));
  }

  page.append(h("p", { class: "muted page__footnote", text: `快照生成 ${formatDateTime(meta?.generated_at)} · 数据源 ${payload.source ?? "未知"} · 仅研究用途，不构成投资建议` }));
  announce?.(`${q.name ?? symbol} 最新价 ${formatPrice(q.close, digits)}，涨跌幅 ${formatPercent(q.change_pct)}`);
}
