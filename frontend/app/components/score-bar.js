/** 趋势评分分段刻度条：6 段刻度 + 当前值游标，颜色不作为唯一编码（附数值与 aria）。 */
import { SCORE_SEGMENTS } from "../core/constants.js";
import { h } from "../core/dom.js";

export function scoreFill(score) {
  if (score === null || score === undefined || score === "") return null;
  const num = Number(score);
  if (!Number.isFinite(num)) return null;
  return Math.min(100, Math.max(0, num));
}

export function renderScoreBar(score, { segments = SCORE_SEGMENTS, label = "趋势评分" } = {}) {
  const fill = scoreFill(score);
  const track = h("div", { class: "score-bar__track" },
    ...Array.from({ length: segments }, (_, index) => h("span", {
      // 段中心落在评分之内即点亮；评分缺失时全部保持未点亮
      class: "score-bar__seg" + (fill !== null && ((index + 0.5) / segments) * 100 <= fill ? " score-bar__seg--on" : ""),
    })),
    h("span", { class: "score-bar__cursor", style: `left:${fill ?? 0}%`, "aria-hidden": "true" }),
  );
  return h("div", {
    class: "score-bar", role: "meter", "aria-label": label,
    "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": fill,
  },
    track,
    h("div", { class: "score-bar__ticks", "aria-hidden": "true" },
      ...Array.from({ length: segments + 1 }, (_, index) => h("span", { text: String(Math.round((100 * index) / segments)) }))),
  );
}
