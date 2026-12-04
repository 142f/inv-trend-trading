/** 极简 DOM 构建器：避免引入框架，同时保证结构可读、可测（纯数据→节点）。 */
/** 文本节点（nodeType 3）在部分环境里不是 Node 实例，需单独识别。 */
const isNode = (value) => value instanceof Node || value?.nodeType === 3;

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = String(value);
    else if (key === "html") el.innerHTML = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
    else el.setAttribute(key, String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(isNode(child) ? child : document.createTextNode(String(child)));
  }
  return el;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function el(selector, root = document) {
  return root.querySelector(selector);
}

/** 批量插入：先在 DocumentFragment 内组装，再一次性挂到父节点。 */
export function fragment(...nodes) {
  const frag = document.createDocumentFragment();
  for (const node of nodes.flat()) {
    if (node === null || node === undefined || node === false) continue;
    frag.append(isNode(node) ? node : document.createTextNode(String(node)));
  }
  return frag;
}

/** replaceChildren 的安全版：过滤 null/undefined/false 并展平（浏览器对 null 会直接抛错）。 */
export function setChildren(node, ...children) {
  node.replaceChildren(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

/** 事件委托：从事件目标向上找最近的匹配祖先（测试环境无 closest 时返回 null）。 */
export function closestFrom(target, selector) {
  return target?.closest?.(selector) ?? null;
}
