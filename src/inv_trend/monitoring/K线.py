"""Server-rendered candlestick panel for one monitoring target.

The dashboard keeps a strict CSP (default-src 'none') and ships no script, so
the chart is inline SVG: candles, key moving averages, a volume strip, a legend
and per-candle <title> tooltips.  Period switching is a query parameter
(?period=W1) rather than a client-side control.

Bars come from the first source that can serve them:

1. the certified data lake (HistoricalDataService.load_bars);
2. the research fetch cache that scripts/美股前100指标.py writes under
   .tmp/yahoo-us-top100/<as-of>/SYMBOL.json (the only OHLCV available for the
   US top-100 universe in this workspace);
3. nothing - the panel then states that explicitly instead of drawing a blank.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pandas as pd

PERIODS: dict[str, str] = {"D1": "日线", "W1": "周线", "M1": "月线"}
CACHE_ROOT = Path(".tmp") / "yahoo-us-top100"
MA_WINDOWS = (10, 20, 60)
UP = "#b3372b"
DOWN = "#1e7d46"
GRID = "#e0e6ee"
MUTED = "#52647b"
MA_COLORS = {10: "#175aba", 20: "#c07a45", 60: "#6b4fa1"}


def _frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.set_index("timestamp").sort_index()
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["open", "high", "low", "close"])


def _latest_cache_dir(root: str | Path) -> Path | None:
    """Newest research-cache bucket, looking at the data root and one level up."""

    base = None
    for candidate in (Path(root), Path(root).parent, Path.cwd()):
        probe = candidate / CACHE_ROOT
        if probe.is_dir():
            base = probe
            break
    if base is None:
        return None
    buckets = sorted((item for item in base.iterdir() if item.is_dir()), reverse=True)
    return buckets[0] if buckets else None

def load_daily_bars(root: str | Path, symbol: str, repository: Any = None) -> tuple[pd.DataFrame | None, str]:
    """Return (bars, source_label) or (None, reason) when nothing is usable."""

    if repository is not None:
        for kwargs in ({}, {"allow_research": True}):
            try:
                frame = repository.load_bars(symbol, "D1", **kwargs)
            except Exception:  # noqa: BLE001 - certification errors are expected here
                continue
            if frame is not None and len(frame):
                view = frame[["open", "high", "low", "close", "volume"]].copy()
                if not isinstance(view.index, pd.DatetimeIndex):
                    view.index = pd.to_datetime(view.index, errors="coerce", utc=True)
                if view.index.isna().any():
                    return None, "行情缺少可用的时间索引，无法绘制 K 线"
                return view, "数据湖（已认证）"
    cache = _latest_cache_dir(root)
    if cache is None:
        return None, "未找到行情来源（数据湖未认证，且没有研究缓存）"
    payload = cache / (symbol.upper() + ".json")
    if not payload.is_file():
        return None, "研究缓存里没有该标的（" + cache.name + "）"
    rows = json.loads(payload.read_text(encoding="utf-8")).get("rows") or []
    if not rows:
        return None, "研究缓存为空（" + payload.name + "）"
    return _frame(rows), "研究缓存 " + cache.name


def resample(bars: pd.DataFrame, period: str) -> pd.DataFrame:
    """Aggregate daily bars into the requested period; D1 stays untouched.

    Weeks start on Monday and months on the 1st; the aggregated frame keeps a
    ``last_at`` column so the panel can report the real last trading date instead
    of the period label.
    """

    period = period.upper()
    if period == "D1":
        return bars
    rule = {"W1": "W-SUN", "M1": "M"}.get(period)
    if rule is None:
        raise ValueError("unsupported period: " + period)
    frame = bars.copy()
    frame["last_at"] = frame.index
    key = pd.Series(frame.index, index=frame.index).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.to_period(rule)
    grouped = frame.groupby(key.values).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        last_at=("last_at", "max"),
    )
    grouped.index = grouped.index.to_timestamp()
    return grouped.dropna(subset=["open", "high", "low", "close"])

def zone_of(last_bar: date, today: date | None = None) -> tuple[bool, int, date]:
    """Compare the last bar with the latest expected US trading day (weekdays only)."""

    today = today or datetime.now().date()
    expected = today
    while expected.weekday() >= 5:
        expected -= timedelta(days=1)
    return last_bar >= expected, max(0, (expected - last_bar).days), expected


def summary(bars: pd.DataFrame) -> dict:
    highs, lows = bars["high"], bars["low"]
    last = bars["last_at"].iloc[-1].date() if "last_at" in bars.columns else bars.index[-1].date()
    return {
        "start": bars.index[0].date(),
        "end": last,
        "high": float(highs.max()),
        "low": float(lows.min()),
        "count": int(len(bars)),
        "change_pct": float((bars["close"].iloc[-1] / bars["close"].iloc[0] - 1) * 100),
    }

def _path(points: list[tuple[float, float]]) -> str:
    return " ".join(("M" if index == 0 else "L") + f"{x:.1f},{y:.1f}" for index, (x, y) in enumerate(points))


def render_svg(bars: pd.DataFrame, *, symbol: str, period: str, width: int = 980) -> str:
    """Candles + MA10/20/60 + volume strip as one inline SVG."""

    stats = summary(bars)
    height = 470
    pad_left, pad_right, pad_top = 12, 74, 18
    price_h, gap, volume_h = 330, 16, 66
    plot_w = width - pad_left - pad_right
    closes = bars["close"]
    ma = {window: closes.rolling(window).mean() for window in MA_WINDOWS}
    span = stats["high"] - stats["low"] or 1.0
    top = stats["high"] + span * 0.04
    bottom = stats["low"] - span * 0.04
    scale = price_h / (top - bottom)
    step = plot_w / max(len(bars), 1)
    body_w = max(step * 0.62, 1.2)

    def y_of(value: float) -> float:
        return pad_top + (top - value) * scale

    parts = [
        f'<svg class="kline" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{escape(symbol)} {escape(PERIODS.get(period, period))} K线图" '
        'xmlns="http://www.w3.org/2000/svg">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#fff"/>',
    ]
    for index in range(5):
        value = bottom + (top - bottom) * index / 4
        y = y_of(value)
        parts.append(f'<line x1="{pad_left}" y1="{y:.1f}" x2="{pad_left + plot_w}" y2="{y:.1f}" stroke="{GRID}"/>')
        parts.append(f'<text x="{pad_left + plot_w + 6}" y="{y + 4:.1f}" font-size="11" fill="{MUTED}">{value:,.2f}</text>')
    for index, (stamp, row) in enumerate(bars.iterrows()):
        x = pad_left + step * (index + 0.5)
        color = UP if row["close"] >= row["open"] else DOWN
        parts.append(f'<line x1="{x:.1f}" y1="{y_of(row["high"]):.1f}" x2="{x:.1f}" y2="{y_of(row["low"]):.1f}" stroke="{color}"/>')
        y_open, y_close = y_of(row["open"]), y_of(row["close"])
        y_top, body_height = min(y_open, y_close), max(abs(y_close - y_open), 1.0)
        parts.append(f'<rect x="{x - body_w / 2:.1f}" y="{y_top:.1f}" width="{body_w:.2f}" height="{body_height:.2f}" fill="{color}"/>')
        parts.append(
            f'<title>{stamp.date()} 开 {row["open"]:,.2f} 高 {row["high"]:,.2f}'
            f' 低 {row["low"]:,.2f} 收 {row["close"]:,.2f} 量 {int(row["volume"]):,}</title>'
        )
    for window in MA_WINDOWS:
        series = ma[window]
        points = [(pad_left + step * (i + 0.5), y_of(value)) for i, value in enumerate(series) if pd.notna(value)]
        if len(points) > 1:
            parts.append(f'<path d="{_path(points)}" fill="none" stroke="{MA_COLORS[window]}" stroke-width="1.6"/>')
    for value, label, dash in ((stats["high"], "区间最高", "6 4"), (stats["low"], "区间最低", "2 3")):
        y = y_of(value)
        parts.append(f'<line x1="{pad_left}" y1="{y:.1f}" x2="{pad_left + plot_w}" y2="{y:.1f}" stroke="{MUTED}" stroke-dasharray="{dash}"/>')
        parts.append(f'<text x="{pad_left + 4}" y="{y - 4:.1f}" font-size="11" fill="{MUTED}">{label} {value:,.2f}</text>')
    volume_top = pad_top + price_h + gap
    volume_peak = float(bars["volume"].max()) or 1.0
    for index, (stamp, row) in enumerate(bars.iterrows()):
        x = pad_left + step * (index + 0.5)
        bar_h = (float(row["volume"]) / volume_peak) * volume_h
        color = UP if row["close"] >= row["open"] else DOWN
        parts.append(f'<rect x="{x - body_w / 2:.1f}" y="{volume_top + volume_h - bar_h:.1f}" width="{body_w:.2f}" height="{bar_h:.1f}" fill="{color}" opacity="0.55"/>')
    parts.append(f'<text x="{pad_left}" y="{volume_top - 4}" font-size="11" fill="{MUTED}">成交量</text>')
    for index in sorted({0, len(bars) // 2, len(bars) - 1}):
        x = pad_left + step * (index + 0.5)
        parts.append(f'<text x="{x:.1f}" y="{volume_top + volume_h + 16}" font-size="11" fill="{MUTED}" text-anchor="middle">{bars.index[index].date()}</text>')
    parts.append("</svg>")
    return "".join(parts)

_CSS = (
    "<style>"
    ".kpanel{background:#fff;border:1px solid #e0e6ee;border-radius:12px;padding:16px 18px 10px;margin:16px 0}"
    ".kpanel h2{margin:0 0 6px;font-size:18px}"
    ".ktabs{display:flex;gap:8px;margin:10px 0}"
    ".ktabs a{padding:4px 12px;border:1px solid #c9d4e2;border-radius:999px;font-size:13px;"
    "text-decoration:none;color:#33465f}"
    ".ktabs a.on{background:#175aba;border-color:#175aba;color:#fff;font-weight:700}"
    ".klegend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:#33465f;margin:6px 0 10px}"
    ".klegend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;"
    "vertical-align:middle}"
    ".klegend i.line{height:3px;width:16px}"
    ".klegend i.dash{height:0;width:16px;border-top:2px dashed #52647b}"
    ".kline{width:100%;height:auto;border:1px solid #eef2f8;border-radius:8px;background:#fff}"
    ".kstats{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}"
    ".kstats span{background:#f5f7fb;border:1px solid #e0e6ee;border-radius:999px;padding:4px 12px;"
    "font-size:12px}"
    ".kstats b{font-variant-numeric:tabular-nums;margin-left:6px}"
    ".stale{background:#fbe6e2;border:1px solid #e8b4ab;color:#8d2b1f;border-radius:10px;"
    "padding:10px 14px;margin:10px 0;font-size:13px}"
    ".fresh{background:#e2f4e9;border:1px solid #b6ddc6;color:#1f6b45;border-radius:10px;"
    "padding:10px 14px;margin:10px 0;font-size:13px}"
    "@media(max-width:600px){.kpanel{padding:12px}.kstats span{font-size:11px}}"
    "</style>"
)


def _legend(period: str) -> str:
    return (
        '<div class="klegend">'
        f'<span><i style="background:{UP}"></i>上涨</span>'
        f'<span><i style="background:{DOWN}"></i>下跌</span>'
        f'<span><i class="line" style="background:{MA_COLORS[10]}"></i>MA10</span>'
        f'<span><i class="line" style="background:{MA_COLORS[20]}"></i>MA20</span>'
        f'<span><i class="line" style="background:{MA_COLORS[60]}"></i>MA60</span>'
        '<span><i class="dash"></i>区间高/低</span>'
        '<span class="muted">烛身悬浮可看当日开高低收</span>'
        f'<span class="muted">当前周期：{escape(PERIODS.get(period, period))}</span>'
        "</div>"
    )


def freshness_report(root: str | Path) -> dict:
    """Day-level freshness of the newest research cache (used at dashboard start)."""

    cache = _latest_cache_dir(root)
    if cache is None:
        return {"as_of": None, "fresh": False, "reason": "no cache"}
    try:
        as_of = date.fromisoformat(cache.name)
    except ValueError:
        return {"as_of": cache.name, "fresh": False, "reason": "cache bucket not dated"}
    fresh, behind, expected = zone_of(as_of)
    return {
        "as_of": str(as_of),
        "expected_latest_trading_day": str(expected),
        "days_behind": behind,
        "fresh": fresh,
        "symbols": len(list(cache.glob("*.json"))),
    }

TRAFI_ROOT = Path("artifacts") / "okx_trafi"
BASIS_LABELS: dict[str, str] = {"spot": "现货（美股）", "swap": "合约（OKX Trafi）"}


def _trafi_root(root: str | Path) -> Path:
    """看板的 data_root 常是 data/，快照在仓库根的 artifacts/ 下，向上探测一级。"""

    base = Path(root)
    for candidate in (base, base.parent, Path(".")):
        if (candidate / TRAFI_ROOT / "latest.json").is_file():
            return candidate
    return base


def _trafi_row(root: str | Path, symbol: str) -> dict | None:
    """本地 OKX Trafi 快照里该标的的合约行；没有就返回 None（不猜映射）。"""

    latest = _trafi_root(root) / TRAFI_ROOT / "latest.json"
    if not latest.is_file():
        return None
    try:
        snapshot = json.loads(latest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    wanted = symbol.upper()
    matches = [
        row for row in (snapshot.get("rows") or [])
        if str(row.get("spot_symbol") or "").upper() == wanted and row.get("inst_id")
    ]
    if not matches:
        return None
    # 同一标的可能同时有永续与远期合约：默认展示永续（更贴近现货连续性）。
    matches.sort(key=lambda row: (0 if str(row.get("market_type", "")).endswith("_perp") else 1,
                                  str(row.get("inst_id"))))
    return matches[0]


def _load_swap_bars(root: str | Path, inst_id: str, bar: str = "1Dutc") -> tuple[pd.DataFrame | None, str]:
    """合约口径 K 线：只读 OKX Trafi 本地快照，绝不用现货数据顶替。"""

    path = _trafi_root(root) / TRAFI_ROOT / "candles" / bar / (inst_id + ".json")
    if not path.is_file():
        return None, ("合约 K 线未拉取：" + str(path) + "（运行 scripts/OKX_Trafi同步_v1.py --candle-limit 200）")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, "合约 K 线快照不可读：" + str(exc)
    rows = payload.get("bars") if isinstance(payload, dict) else None
    if not rows:
        return None, "合约 K 线快照为空"
    records = []
    for row in rows:
        try:
            records.append({
                "timestamp": pd.Timestamp(int(str(row[0])), unit="ms", tz="UTC"),
                "open": row[1], "high": row[2], "low": row[3], "close": row[4], "volume": row[5],
            })
        except (TypeError, ValueError, IndexError):
            continue
    if not records:
        return None, "合约 K 线快照解析后为空"
    return _frame(records), "OKX Trafi " + inst_id


def _basis_nav(base_path: str, period: str, current: str, has_swap: bool) -> str:
    if not has_swap:
        return ""
    links = []
    for key, label in (("spot", "现货（美股）"), ("swap", "合约（Trafi）")):
        params = {"period": period}
        if key == "swap":
            params["basis"] = "swap"
        href = escape(base_path) + "?" + escape(urlencode(params))
        marker = ' class="on" aria-current="true"' if key == current else ""
        links.append('<a' + marker + ' href="' + href + '">' + escape(label) + "</a>")
    return '<nav class="ktabs" aria-label="口径切换（现货 / 合约）">' + "".join(links) + "</nav>"


def render_panel(*, root: str | Path, symbol: str, frame: str, period: str,
                 repository: Any = None, base_path: str = "", basis: str = "spot") -> str:
    """Full K-line section: 口径（现货/合约）切换 + 时效横幅 + 周期切换 + 图 + 统计。"""

    period = period.upper()
    if period not in PERIODS:
        period = "D1"
    basis = basis if basis in BASIS_LABELS else "spot"
    row = _trafi_row(root, symbol)
    has_swap = row is not None
    if basis == "swap":
        return _render_swap_panel(root=root, symbol=symbol, period=period, row=row,
                                  base_path=base_path)
    bars, source = load_daily_bars(root, symbol, repository)
    if bars is None:
        return (_CSS + '<section class="kpanel"><h2>K 线 · 现货（美股）</h2>'
                + _basis_nav(base_path, period, "spot", has_swap)
                + '<p class="stale">暂无可用行情：' + escape(source) + "</p></section>")
    if not isinstance(bars.index, pd.DatetimeIndex):
        return (_CSS + '<section class="kpanel"><h2>K 线 · 现货（美股）</h2>'
                + '<p class="stale">行情缺少时间索引，无法绘制。</p></section>')
    view = resample(bars, period)
    stats = summary(view)
    # Freshness is a property of the underlying daily data, not of the aggregation label.
    daily_end = bars.index[-1].date()
    fresh, behind, expected = zone_of(daily_end)
    banner = (
        f'<p class="fresh">数据最新：最后一根日线 {daily_end} 与最近交易日一致（{escape(source)}，'
        f'按工作日近似，未含美股节假日）。口径：现货（美股），不含合约价格。</p>' if fresh else
        f'<p class="stale">数据不是最新交易日：最后一根日线为 <b>{daily_end}</b>，'
        f'最近交易日应为 <b>{expected}</b>，落后 <b>{behind}</b> 天（来源 {escape(source)}，'
        f'按工作日近似，未含美股节假日）。口径：现货（美股），不含合约价格。</p>'
    )
    tabs = _period_tabs(base_path, period, "spot")
    stats_html = _stats_html(stats)
    title = escape(symbol) + " · " + escape(PERIODS[period]) + " K 线（现货 · " + str(stats["count"]) + " 根）"
    return (
        _CSS
        + '<section class="kpanel" id="kline"><h2>' + title + "</h2>"
        + _basis_nav(base_path, period, "spot", has_swap)
        + banner
        + '<nav class="ktabs" aria-label="时间周期切换">' + tabs + "</nav>"
        + _legend(period)
        + render_svg(view, symbol=symbol, period=period)
        + '<div class="kstats">' + stats_html + "</div>"
        + "</section>"
    )


def _render_swap_panel(*, root: str | Path, symbol: str, period: str,
                       row: dict | None, base_path: str) -> str:
    """衍生品口径：合约价单独成图，并明确标注来源与合约类型。"""

    head_nav = _basis_nav(base_path, period, "swap", True)
    if row is None:
        return (_CSS + '<section class="kpanel"><h2>K 线 · 合约（OKX Trafi）</h2>'
                + '<p class="stale">该标的没有对应的 OKX Trafi 合约，只有现货口径；'
                + "不会用现货数据冒充合约。</p></section>")
    inst_id = str(row.get("inst_id"))
    bars, source = _load_swap_bars(root, inst_id)
    note = ('<p class="stale"><b>合约口径</b>：数据来源 ' + escape(str(row.get("data_source") or "OKX Trafi"))
            + "，合约 " + escape(inst_id) + " · " + escape(str(row.get("contract_type") or "")) 
            + "；价格不复权，资金费率 8 小时结算（最新 "
            + escape(str(row.get("funding_rate") if row.get("funding_rate") is not None else "—"))
            + "）。此图与美股现货 K 线是两条独立序列，不做混合展示。</p>")
    if bars is None or not isinstance(bars.index, pd.DatetimeIndex) or bars.empty:
        return (_CSS + '<section class="kpanel" id="kline"><h2>K 线 · 合约 ' + escape(inst_id) + "</h2>"
                + head_nav + note
                + '<p class="stale">' + escape(str(source)) + "</p></section>")
    view = resample(bars, period)
    stats = summary(view)
    title = escape(symbol) + " · " + escape(PERIODS[period]) + " K 线（合约 " + escape(inst_id) + " · " + str(stats["count"]) + " 根）"
    return (
        _CSS
        + '<section class="kpanel" id="kline"><h2>' + title + "</h2>"
        + head_nav + note
        + '<nav class="ktabs" aria-label="时间周期切换">' + _period_tabs(base_path, period, "swap") + "</nav>"
        + _legend(period)
        + render_svg(view, symbol=symbol, period=period)
        + '<div class="kstats">' + _stats_html(stats) + "</div>"
        + "</section>"
    )


def _period_tabs(base_path: str, period: str, basis: str) -> str:
    items = []
    for key, label in PERIODS.items():
        params = {"period": key}
        if basis == "swap":
            params["basis"] = "swap"
        marker = '<a class="on" href="' if key == period else '<a href="'
        items.append(marker + escape(base_path) + "?" + escape(urlencode(params)) + '">' + escape(label) + "</a>")
    return "".join(items)


def _stats_html(stats: dict) -> str:
    return "".join(
        "<span>" + label + "<b>" + value + "</b></span>" for label, value in (
            ("起始时间", str(stats["start"])),
            ("结束时间", str(stats["end"])),
            ("区间最低", format(stats["low"], ",.2f")),
            ("区间最高", format(stats["high"], ",.2f")),
            ("区间涨跌", format(stats["change_pct"], "+.2f") + "%"),
            ("K 线数", str(stats["count"])),
        )
    )
