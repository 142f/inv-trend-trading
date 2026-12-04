/** 三态呈现：加载（骨架）/ 空（说明与出口）/ 异常（显性报错 + 重试）。三者互不复用。 */
import { h } from "../core/dom.js";

export function renderErrorBox(message, { onRetry = null, title = "加载失败" } = {}) {
  return h("div", { class: "error-box", role: "alert" },
    h("strong", { text: title }),
    h("span", { text: message }),
    onRetry ? h("button", { class: "btn btn--ghost", type: "button", text: "重试", onclick: () => onRetry() }) : null,
  );
}

export function renderEmptyState(title, hint, action = null) {
  return h("div", { class: "empty-state", role: "status" },
    h("strong", { text: title }),
    hint ? h("span", { class: "muted", text: hint }) : null,
    action,
  );
}

export function renderSkeletonTable(rows = 6, cols = 6) {
  return h("div", { class: "table-wrap", "aria-hidden": "true" },
    h("table", { class: "data" },
      h("tbody", {}, ...Array.from({ length: rows }, () => h("tr", { class: "skeleton-row" },
        ...Array.from({ length: cols }, () => h("td", {}, h("span", { class: "skeleton" }))))))));
}

export function renderSkeletonCards(count = 4, height = 96) {
  return Array.from({ length: count }, () => h("div", { class: "skeleton", style: `height:${height}px`, "aria-hidden": "true" }));
}
