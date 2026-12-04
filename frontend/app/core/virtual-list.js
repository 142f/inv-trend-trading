/** 窗口化渲染（纯计算）：给定滚动位置与行高，返回需渲染的区间与上下占位高度。 */
export function computeWindow({ scrollTop = 0, viewportHeight = 0, rowHeight = 0, count = 0, overscan = 8 } = {}) {
  // 无布局信息（测试环境或首帧未测量）时退化为全量渲染
  if (!(rowHeight > 0) || !(viewportHeight > 0)) return { start: 0, end: count, topPad: 0, bottomPad: 0, virtual: false };
  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  // 滚到末尾时渲染到最后一行为止，避免底部多出一条占位行
  const atEnd = scrollTop + viewportHeight >= count * rowHeight - 1;
  const end = atEnd ? count : Math.min(count, Math.ceil((scrollTop + viewportHeight) / rowHeight) + overscan);
  return { start, end, topPad: start * rowHeight, bottomPad: Math.max(0, (count - end) * rowHeight), virtual: true };
}
