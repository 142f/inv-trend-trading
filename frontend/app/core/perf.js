/** 性能打点：performance.mark/measure，结果写入 window.__perf 便于手动读取。 */
const perf = globalThis.performance;

function now() {
  return perf?.now?.() ?? Date.now();
}

function store() {
  if (!globalThis.__perf) globalThis.__perf = { measures: {}, firstInteractive: null };
  return globalThis.__perf;
}

export function markStart(name) {
  try { perf?.mark?.(`${name}:start`); } catch { /* 打点失败不影响功能 */ }
  return now();
}

export function markEnd(name, startedAt) {
  const ms = now() - startedAt;
  try {
    perf?.mark?.(`${name}:end`);
    perf?.measure?.(name, `${name}:start`, `${name}:end`);
  } catch { /* 打点失败不影响功能 */ }
  store().measures[name] = Math.round(ms * 100) / 100;
  return ms;
}

/** 同步区间计时：返回 fn 的结果，并把耗时写入 __perf.measures[name]。 */
export function measureSync(name, fn) {
  const startedAt = markStart(name);
  const result = fn();
  markEnd(name, startedAt);
  return result;
}

/** 首个页面完成渲染的时刻（相对导航起点，毫秒）。 */
export function markFirstInteractive() {
  const target = store();
  if (target.firstInteractive === null) target.firstInteractive = Math.round(now() * 100) / 100;
  return target.firstInteractive;
}
