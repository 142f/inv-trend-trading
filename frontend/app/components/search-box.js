/** 搜索框：防抖 + 键盘导航 + 命中高亮 + 无障碍属性。 */
import { SEARCH_DEBOUNCE_MS } from "../core/constants.js";
import { formatPrice, highlightParts, marketLabel, priceDigits } from "../core/format.js";
import { h } from "../core/dom.js";

export function highlightNodes(text, query) {
  return highlightParts(text, query).map((part) => (part.hit ? h("mark", { class: "hit", text: part.text }) : document.createTextNode(part.text)));
}

export function renderSearchBox({ onQuery, onSelect, debounceMs = SEARCH_DEBOUNCE_MS } = {}) {
  let timer = null;
  let results = [];
  let selected = 0;
  const input = h("input", {
    type: "search", placeholder: "代码 / 名称", "aria-label": "搜索股票", autocomplete: "off",
    "aria-controls": "search-results", "aria-expanded": "false",
  });
  const list = h("ul", { class: "search-results", id: "search-results", role: "listbox", "aria-label": "搜索结果" });
  const root = h("div", { class: "search-wrap", style: "position:relative" },
    h("div", { class: "search-box" }, h("span", { text: "🔍", "aria-hidden": "true" }), input), list);

  const paint = () => {
    const query = input.value;
    input.setAttribute("aria-expanded", results.length ? "true" : "false");
    input.setAttribute("aria-activedescendant", results.length ? `search-option-${selected}` : "");
    list.replaceChildren(...results.map((row, index) => h("li", {
      id: `search-option-${index}`, role: "option", "aria-selected": index === selected ? "true" : "false",
      onclick: () => onSelect?.(row),
    },
      h("span", { class: "search-results__main" }, ...highlightNodes(row.symbol, query), " ", ...highlightNodes(row.name ?? "", query)),
      h("span", { class: "muted num", text: `${marketLabel(row.market)} · ${formatPrice(row.close, priceDigits(row))}` }),
    )));
  };

  const run = async () => {
    const q = input.value.trim();
    if (!q) { results = []; paint(); return; }
    try { results = (await onQuery?.(q)) ?? []; selected = 0; paint(); }
    catch { results = []; paint(); }
  };

  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(run, debounceMs);
  });
  input.addEventListener("keydown", (event) => {
    if (!results.length) return;
    if (event.key === "ArrowDown") { selected = (selected + 1) % results.length; paint(); event.preventDefault(); }
    else if (event.key === "ArrowUp") { selected = (selected - 1 + results.length) % results.length; paint(); event.preventDefault(); }
    else if (event.key === "Enter") { onSelect?.(results[selected]); }
    else if (event.key === "Escape") { results = []; paint(); }
  });
  return { root, input, setResults: (rows) => { results = rows; selected = 0; paint(); } };
}
