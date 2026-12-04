/** 极简 DOM 垫片：仅实现组件用到的 API，用于在 node 中测试渲染逻辑。 */
class FakeNode {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.nodeType = 1;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.className = "";
    this.value = "";
    this._text = "";
    this.listeners = {};
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() {
    if (this._text) return this._text;
    return this.children.map((child) => (child instanceof FakeText ? child.data : child.textContent)).join("");
  }
  set innerHTML(value) { this._html = value; }
  get innerHTML() { return this._html ?? ""; }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
    // 浏览器行为：value 属性会反射到 .value，页面代码直接读 input.value
    if (name === "value") this.value = String(value);
  }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  _adopt(node) {
    if (node instanceof FakeFragment) { for (const child of node.children.slice()) this._adopt(child); return; }
    this.children.push(node);
    if (node && typeof node === "object") node.parentNode = this;
    if (node && node.tagName === "SCRIPT") {
      // 测试环境没有真实脚本执行：立即回调失败，触发页面的降级分支
      setTimeout(() => { if (typeof node.onerror === "function") node.onerror(new Error("script blocked")); }, 0);
    }
  }
  append(...nodes) { for (const node of nodes) this._adopt(node); }
  appendChild(node) { this._adopt(node); return node; }
  replaceChildren(...nodes) { this.children = []; this._text = ""; for (const node of nodes) this._adopt(node); }
  removeChild(node) { this.children = this.children.filter((child) => child !== node); if (node) node.parentNode = null; return node; }
  /** 事件委托用：向上找最近的匹配祖先，支持 "tr" 与 "tr[data-key]" 两种选择器。 */
  closest(selector) {
    const [tag, attr] = String(selector).split("[");
    const match = (node) => {
      if (!node || !node.tagName) return false;
      if (tag && node.tagName !== tag.toUpperCase()) return false;
      return attr ? node.getAttribute(attr.replace(/\]$/, "")) !== null : true;
    };
    let node = this;
    while (node) { if (match(node)) return node; node = node.parentNode ?? null; }
    return null;
  }
  get firstChild() { return this.children[0] ?? null; }
  addEventListener(type, handler) { (this.listeners[type] ??= []).push(handler); }
  removeEventListener(type, handler) { this.listeners[type] = (this.listeners[type] ?? []).filter((fn) => fn !== handler); }
  dispatch(type, event = {}) { for (const fn of this.listeners[type] ?? []) fn({ currentTarget: this, target: this, preventDefault() {}, ...event }); }
  click() { this.dispatch("click"); }
  querySelector(selector) {
    if (typeof selector === "string" && selector.startsWith("#")) {
      const id = selector.slice(1);
      return this.find((node) => node.attributes?.id === id);
    }
    if (selector === "tr:not(.v-spacer)") return this.children.find((node) => node.tagName === "TR" && node.className !== "v-spacer") ?? null;
    return null;
  }
  getBoundingClientRect() { return { width: 0, height: this._height ?? 44, top: 0, left: 0, bottom: 0, right: 0 }; }
  querySelectorAll(selector) {
    if (selector === "tbody tr[data-key]") {
      const out = [];
      for (const tbody of this.findAll((node) => node.tagName === "TBODY")) {
        for (const child of tbody.children) {
          if (child.tagName === "TR" && child.getAttribute("data-key") !== null) out.push(child);
        }
      }
      return out;
    }
    return [];
  }
  focus() { globalThis.document.activeElement = this; }
  contains(node) { return node === this || this.children.includes(node); }
  scrollIntoView() {}
  /** 深度查找：便于断言嵌套结构 */
  find(predicate) {
    if (predicate(this)) return this;
    for (const child of this.children) {
      if (child instanceof FakeText) continue;
      const hit = child.find(predicate);
      if (hit) return hit;
    }
    return null;
  }
  findAll(predicate, acc = []) {
    if (predicate(this)) acc.push(this);
    for (const child of this.children) {
      if (child instanceof FakeText) continue;
      child.findAll(predicate, acc);
    }
    return acc;
  }
  text() { return this.textContent; }
}
class FakeText {
  constructor(data) { this.data = String(data); this.tagName = "#text"; this.nodeType = 3; }
  get textContent() { return this.data; }
}
class FakeFragment {
  constructor() { this.children = []; }
  append(...nodes) { for (const node of nodes) this.children.push(node); }
}
class FakeDocument {
  constructor() { this.documentElement = new FakeNode("html"); this.activeElement = null; }
  createElement(tag) { return new FakeNode(tag); }
  createDocumentFragment() { return new FakeFragment(); }
  createTextNode(data) { return new FakeText(data); }
  getElementById() { return null; }
  querySelector() { return null; }
  head = new FakeNode("head");
}
export function installDom({ hash = "#/overview" } = {}) {
  const doc = new FakeDocument();
  globalThis.Node = FakeNode;
  globalThis.document = doc;
  globalThis.location = { hash, origin: "http://localhost" };
  globalThis.addEventListener = () => {};
  globalThis.removeEventListener = () => {};
  globalThis.localStorage = createStorage();
  return doc;
}
export function createStorage(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value); },
    removeItem: (key) => { delete data[key]; },
    dump: () => ({ ...data }),
  };
}
export { FakeNode, FakeText, FakeFragment };
