/** 指标体系：按后端分组渲染，组内给出「布尔检查通过率」；数值型分组不给判定。 */
import { NULL_TEXT } from "../core/constants.js";
import { h } from "../core/dom.js";
import { renderScoreBar } from "./score-bar.js";

/** 通过率只统计布尔检查（值域 是/否）；无布尔检查的分组返回 null，不伪造判定。 */
export function groupPassRate(items) {
  const flags = (items ?? []).filter((item) => item?.value === "是" || item?.value === "否");
  if (!flags.length) return null;
  const passed = flags.filter((item) => item.value === "是").length;
  return { passed, total: flags.length, pct: (passed / flags.length) * 100 };
}

export function renderPassRate(rate) {
  if (!rate) return h("span", { class: "chip", title: "该组为数值指标，后端未给出通过/不通过判定", text: `通过率 ${NULL_TEXT}` });
  return h("span", {
    class: "chip " + (rate.pct >= 50 ? "chip--up" : "chip--down"),
    title: `布尔检查 ${rate.passed}/${rate.total} 成立`,
    text: `通过率 ${rate.passed}/${rate.total}`,
  });
}

export function renderIndicatorSection(indicators) {
  const metaParts = [
    `样本 ${indicators.bar_count ?? 0} 根`,
    `基准 ${indicators.last_bar ?? indicators.as_of ?? NULL_TEXT}`,
    indicators.warmup_ok ? "预热完成" : "样本不足",
    indicators.source ? `源 ${indicators.source}` : null,
  ].filter(Boolean);
  const section = h("section", { class: "card" },
    h("div", { class: "card__title" }, h("h2", { text: "指标体系" }), h("span", { class: "chip", text: metaParts.join(" · ") })),
  );
  const score = indicators.trend_score;
  section.append(h("div", { class: "score" },
    h("div", { class: "score__head" },
      h("span", { class: "score__value num", text: score === null || score === undefined ? NULL_TEXT : `${score} / 100` }),
      h("span", { class: "muted", text: "6 项结构检查的成立比例，非收益预测" }),
    ),
    renderScoreBar(score, { label: "趋势评分" }),
  ));
  for (const group of indicators.groups ?? []) {
    const rate = groupPassRate(group.items);
    section.append(h("div", { class: "group-head" }, h("h3", { text: group.title }), renderPassRate(rate)));
    section.append(h("div", { class: "stat-grid" }, ...(group.items ?? []).map((item) => h("div", { class: "stat" },
      h("span", { class: "stat__label", text: item.label }),
      h("span", { class: `stat__value num ${item.cls ?? ""}`.trim(), text: item.value ?? NULL_TEXT }),
    ))));
  }
  if (indicators.missing?.length) {
    section.append(h("div", { class: "gap-note" },
      h("span", { class: "muted", text: "样本不足未计算：" }),
      ...indicators.missing.map((name) => h("span", { class: "chip chip--warn", text: name })),
    ));
  }
  return section;
}
