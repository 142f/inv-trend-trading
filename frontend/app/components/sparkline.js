/** 内联 SVG 迷你走势：32×16 默认尺寸，线宽由 vector-effect 保持；无数据显式渲染占位符。 */
import { h } from "../core/dom.js";
import { sparklineModel } from "../charts/sparkline.js";

// path 只由本模块生成的数字构成；插入前再做一次白名单校验，避免任何非路径字符进入 innerHTML。
const PATH_GUARD = /^[\d.\-MLZ ]*$/;

export function renderSparkline(values, { width = 32, height = 16, label = "迷你走势", direction = null } = {}) {
  const model = sparklineModel(values, { width, height });
  const dir = direction ?? model?.direction ?? "flat";
  const host = h("span", { class: `spark spark--${dir}`, role: "img", "aria-label": label });
  if (!model || !PATH_GUARD.test(model.d)) {
    host.className = "spark spark--empty";
    host.textContent = "—";
    host.setAttribute("aria-label", `${label}：数据不足`);
    return host;
  }
  host.innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path d="${model.d}" vector-effect="non-scaling-stroke"/></svg>`;
  return host;
}
