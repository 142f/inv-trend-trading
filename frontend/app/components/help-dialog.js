/** 快捷键帮助浮层：? 打开，Esc 或点击遮罩关闭，关闭后焦点回到触发元素。 */
import { h } from "../core/dom.js";

export const SHORTCUTS = Object.freeze([
  { keys: "/", label: "聚焦搜索框" },
  { keys: "j / k", label: "表格下一行 / 上一行" },
  { keys: "Enter", label: "进入当前行标的详情" },
  { keys: "Esc", label: "关闭浮层 / 退出输入框" },
  { keys: "?", label: "打开或关闭快捷键帮助" },
]);

export function renderHelpDialog({ onClose = null } = {}) {
  let returnFocus = null;
  const closeButton = h("button", { class: "btn", type: "button", text: "关闭", onclick: () => close() });
  const panel = h("div", { class: "help__panel", role: "dialog", "aria-modal": "true", "aria-labelledby": "help-title", tabindex: "-1" },
    h("h2", { id: "help-title", text: "键盘快捷键" }),
    h("dl", { class: "help__list" }, ...SHORTCUTS.flatMap((item) => [h("dt", { text: item.keys }), h("dd", { text: item.label })])),
    closeButton,
  );
  const element = h("div", { class: "help", hidden: "hidden" }, panel);
  const open = () => {
    returnFocus = globalThis.document?.activeElement ?? null;
    element.removeAttribute("hidden");
    closeButton.focus?.();
  };
  function close() {
    element.setAttribute("hidden", "hidden");
    returnFocus?.focus?.();
    onClose?.();
  }
  element.addEventListener("click", (event) => { if (event.target === element) close(); });
  return { element, open, close, isOpen: () => element.getAttribute("hidden") === null };
}
