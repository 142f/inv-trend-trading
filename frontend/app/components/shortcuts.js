/** 全局键盘：/ 聚焦搜索、j/k 表格行移动、Esc 关闭浮层、? 快捷键帮助。 */

export function isTypingTarget(node) {
  const tag = node?.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(node?.isContentEditable);
}

const rowIndex = (row) => Number(row.getAttribute("data-index"));

/** 在表格内按 data-index 移动焦点；目标行不在渲染窗口时先滚动一格再聚焦。 */
export function moveRowFocus(table, delta, { doc = globalThis.document, schedule = globalThis.requestAnimationFrame ?? ((fn) => setTimeout(fn, 16)) } = {}) {
  const rows = [...table.querySelectorAll("tbody tr[data-key]")];
  if (!rows.length) return null;
  const active = doc.activeElement;
  const current = rows.find((row) => row === active || row.contains?.(active));
  const currentIndex = current ? rowIndex(current) : -1;
  const targetIndex = currentIndex === -1 ? (delta > 0 ? rowIndex(rows[0]) : rowIndex(rows.at(-1))) : currentIndex + delta;
  const focus = () => {
    const row = [...table.querySelectorAll("tbody tr[data-key]")].find((candidate) => rowIndex(candidate) === targetIndex);
    if (!row) return null;
    row.focus?.();
    row.scrollIntoView?.({ block: "nearest" });
    return row;
  };
  const hit = focus();
  if (hit) return hit;
  const wrap = table.closest?.(".table-wrap");
  const step = (current ?? rows[0]).getBoundingClientRect?.().height || 44;
  if (wrap) wrap.scrollTop = Math.max(0, (wrap.scrollTop ?? 0) + delta * step);
  schedule(() => schedule(() => focus()));
  return null;
}

/**
 * @param {{root?: Document, win?: Window, onHelp?: Function, onEscape?: Function}} options
 * @returns {() => void} 卸载函数
 */
export function installShortcuts({ root = globalThis.document, win = globalThis, onHelp = null, onEscape = null } = {}) {
  const handler = (event) => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    const typing = isTypingTarget(event.target);
    if (event.key === "Escape") { onEscape?.(); return; }
    if (typing) return;
    if (event.key === "/") {
      const input = root.querySelector(".app-header__aside input");
      if (input) { event.preventDefault?.(); input.focus?.(); }
      return;
    }
    if (event.key === "?") { event.preventDefault?.(); onHelp?.(); return; }
    if (event.key === "j" || event.key === "k") {
      const table = root.querySelector("#view table.data");
      if (table) { event.preventDefault?.(); moveRowFocus(table, event.key === "j" ? 1 : -1); }
    }
  };
  win.addEventListener("keydown", handler);
  return () => win.removeEventListener("keydown", handler);
}
