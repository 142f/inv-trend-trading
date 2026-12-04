/** 指标纯函数：无 DOM、无第三方依赖，供图表与测试共用。输入缺失返回 null 占位。 */
export function sma(values, window) {
  const out = new Array(values.length).fill(null);
  if (window <= 0) return out;
  // 逐窗口求和：窗口内任一空值即视为无效，不做跨缺口的错误累计。
  for (let i = window - 1; i < values.length; i += 1) {
    let sum = 0;
    let valid = true;
    for (let j = i - window + 1; j <= i; j += 1) {
      const v = values[j];
      if (v === null || v === undefined || Number.isNaN(v)) { valid = false; break; }
      sum += v;
    }
    if (valid) out[i] = sum / window;
  }
  return out;
}

export function ema(values, window) {
  const out = new Array(values.length).fill(null);
  if (window <= 0) return out;
  const k = 2 / (window + 1);
  let prev = null;
  for (let i = 0; i < values.length; i += 1) {
    const v = values[i];
    if (v === null || v === undefined || Number.isNaN(v)) continue;
    prev = prev === null ? v : v * k + prev * (1 - k);
    if (i >= window - 1) out[i] = prev;
  }
  return out;
}

export function boll(values, window = 20, mult = 2) {
  const mid = sma(values, window);
  const upper = new Array(values.length).fill(null);
  const lower = new Array(values.length).fill(null);
  for (let i = window - 1; i < values.length; i += 1) {
    if (mid[i] === null) continue;
    const slice = values.slice(i - window + 1, i + 1);
    if (slice.some((v) => v === null || Number.isNaN(v))) continue;
    const mean = mid[i];
    const variance = slice.reduce((acc, v) => acc + (v - mean) ** 2, 0) / window;
    const sd = Math.sqrt(variance);
    upper[i] = mean + mult * sd;
    lower[i] = mean - mult * sd;
  }
  return { mid, upper, lower };
}

export function macd(values, fast = 12, slow = 26, signal = 9) {
  const fastEma = ema(values, fast);
  const slowEma = ema(values, slow);
  const dif = values.map((_, i) => (fastEma[i] === null || slowEma[i] === null ? null : fastEma[i] - slowEma[i]));
  const difFilled = dif.map((v) => v ?? 0);
  const deaRaw = ema(difFilled, signal);
  const dea = deaRaw.map((v, i) => (dif[i] === null ? null : v));
  const hist = dif.map((v, i) => (v === null || dea[i] === null ? null : (v - dea[i]) * 2));
  return { dif, dea, hist };
}

export function rsi(values, window = 14) {
  const out = new Array(values.length).fill(null);
  let gain = 0, loss = 0;
  for (let i = 1; i < values.length; i += 1) {
    const cur = values[i], prev = values[i - 1];
    if (cur === null || prev === null || Number.isNaN(cur) || Number.isNaN(prev)) continue;
    const change = cur - prev;
    const up = Math.max(change, 0), down = Math.max(-change, 0);
    if (i <= window) {
      gain += up / window; loss += down / window;
      if (i === window) out[i] = toRsi(gain, loss);
    } else {
      gain = (gain * (window - 1) + up) / window;
      loss = (loss * (window - 1) + down) / window;
      out[i] = toRsi(gain, loss);
    }
  }
  return out;
}

function toRsi(gain, loss) {
  if (gain + loss === 0) return 50;
  return (100 * gain) / (gain + loss);
}
