"""Render the US top-100 investment decision desk; presentation only.

All scoring comes pre-derived in ``row["decision"]`` (see
:mod:`inv_trend.application.market_panels.决策推导`); this module only
presents zones, cards and details.  Data stays embedded so the page is
self-contained behind the read-only preview server.
"""

from __future__ import annotations

from html import escape
from typing import Any, Mapping

from .公共 import DESK_META_KEYS, fmt_money, fmt_pct, render_document, render_meta

_DISCLAIMER = (
    "决策支持研究工具，非投资建议；数据为 Yahoo research-only 日线收盘口径；"
    "页面不连接券商，下单由用户手动执行。建议股数按单笔风险预算 = 权益×risk_pct ÷ (止损倍数×ATR) 向下取整，"
    "再乘以市场状态系数（震荡/极端风险为 0，弱趋势 0.8，流动性枯竭再打 0.6）。"
    "「状态得分」是启发式分数（0–0.90），用于排序与解释，不是胜率。"
)


def render_decision_desk(payload: dict, meta: dict | None = None) -> str:
    """Assemble the desk from the shared base plus its server-rendered budget."""

    return render_document(
        _TEMPLATE,
        data=payload,
        placeholders={
            "%META%": render_meta(meta, DESK_META_KEYS),
            "%DISCLAIMER%": escape(_DISCLAIMER),
            "%PORTFOLIO%": _portfolio_section(payload),
            "%FIRSTSCREEN%": _first_screen(payload),
        },
    )


def _first_screen(payload: Mapping[str, Any]) -> str:
    """Top strip: market gate, first three executable tickets, warnings, freshness.

    The three tickets are the first three non-zero allocations, i.e. the order
    the allocator already decided; the page never re-sorts them.
    """

    market = payload.get("market") or {}
    gate = market.get("market_gate") or {}
    portfolio = payload.get("portfolio") or {}
    allocations = [
        item for item in portfolio.get("allocations") or []
        if isinstance(item, Mapping) and int(item.get("qty") or 0) > 0
    ][:3]
    tickets = "".join(
        "<li><b>" + escape(str(item.get("symbol"))) + "</b> "
        + ("做多" if item.get("side") == "long" else "做空")
        + " " + str(int(item.get("qty") or 0)) + " 股 · 止损 "
        + fmt_money(item.get("stop")) + " · 风险 " + fmt_money(item.get("risk_amount"))
        + "</li>"
        for item in allocations
    ) or "<li class='note'>今日没有可执行标的（见下方空态分解）</li>"
    status_counts: dict[str, int] = {}
    for row in payload.get("rows") or []:
        kind = str(row.get("status_kind") or "no_data")
        status_counts[kind] = status_counts.get(kind, 0) + 1
    status_line = " · ".join(
        label + " " + str(status_counts.get(key, 0))
        for key, label in (
            ("no_data", "无数据"), ("not_triggered", "未触发"),
            ("not_applicable", "状态不适用"), ("risk_blocked", "风控拦截"),
            ("executable", "可执行"),
        )
    )
    caps_hit = len(portfolio.get("caps_hit") or [])
    counts = (market.get("market_regime") or {}).get("counts") or {}
    extreme = counts.get("EXTREME_RISK", 0)
    health = market.get("data_health") or {}
    failed = health.get("failed", len(payload.get("failed") or []))
    incomplete = health.get("incomplete", len(payload.get("incomplete") or []))
    gate_label = str(gate.get("regime") or "未判定")
    cap = gate.get("cap_scale")
    return (
        '<section class="first" aria-label="首屏摘要">'
        '<div class="box hero"><b>' + escape(gate_label) + ("（降级）" if gate.get("degraded") else "")
        + "</b><span>市场总开关 · 仓位上限 "
        + (escape(str(cap)) if cap is not None else "—") + " · 方向 "
        + escape(str(gate.get("direction") or "—"))
        + (" · 指数缺失，闸门未生效" if gate.get("degraded") else "") + "</span></div>"
        '<div class="box"><b>' + str(len(allocations)) + "/" + str(len(portfolio.get("allocations") or []))
        + "</b><span>今日可执行（组合排序前 3）</span><ol>" + tickets + "</ol></div>"
        '<div class="box' + (" warn" if extreme or caps_hit else "") + '"><b>' + str(extreme) + " · "
        + str(caps_hit) + "</b><span>极端风险标的 · 组合上限命中</span></div>"
        '<div class="box"><b>' + escape(str(payload.get("as_of") or "—")) + "</b><span>数据截止 · 失败 "
        + str(failed) + " · 预热不足 " + str(incomplete) + "</span><span>数据状态：" + escape(status_line)
        + "</span></div>"
        "</section>"
    )


def _portfolio_section(payload: Mapping[str, Any]) -> str:
    """Server-rendered portfolio budget and today's executable tickets.

    The table is rendered in Python so the page is readable without JavaScript;
    the copy/CSV buttons only enhance it.  A payload without a portfolio block
    (older snapshots, unit fixtures) renders nothing at all.
    """

    portfolio = payload.get("portfolio")
    if not isinstance(portfolio, Mapping):
        return ""
    allocations = [item for item in portfolio.get("allocations") or [] if isinstance(item, Mapping)]
    if not allocations:
        return ""
    totals = portfolio.get("totals") or {}
    long_totals = totals.get("long") or {}
    short_totals = totals.get("short") or {}
    caps = portfolio.get("caps") or {}
    boxes = [
        (str(totals.get("positions", 0)), "可执行标的"),
        (fmt_money(totals.get("notional")), "组合名义（$）"),
        (f"{float(totals.get('leverage') or 0):.2f}×", f"杠杆（上限 {caps.get('max_total_leverage', '—')}×）"),
        (fmt_money(totals.get("risk_amount")), f"1N 风险合计（上限 {fmt_pct(float(caps.get('max_total_1n_risk_pct', 0)) * 100)}）"),
        (fmt_pct(totals.get("risk_pct")), "风险占权益"),
        (f"{long_totals.get('positions', 0)} · {fmt_money(long_totals.get('notional'))}", f"多头（风险上限 {fmt_pct(float(caps.get('max_direction_1n_risk_pct', 0)) * 100)}）"),
        (f"{short_totals.get('positions', 0)} · {fmt_money(short_totals.get('notional'))}", "空头"),
    ]
    summary = "".join(
        f'<div class="pf-box"><b>{escape(value)}</b><span>{escape(label)}</span></div>'
        for value, label in boxes
    )
    hits = portfolio.get("caps_hit") or []
    hits_html = "".join(f"<li>{escape(str(item.get('detail')))}</li>" for item in hits if isinstance(item, Mapping))
    rows_html = []
    for index, item in enumerate(allocations, 1):
        side = str(item.get("side"))
        side_label = "做多" if side == "long" else "做空"
        side_cls = "多" if side == "long" else "空"
        qty = int(item.get("qty") or 0)
        suggested = int(item.get("suggested_qty") or qty)
        qty_text = str(qty) if not item.get("capped") else f"{qty}（建议 {suggested}）"
        ticket = f"{item.get('symbol')}\t{side_label}\t{qty}\t{fmt_money(item.get('price'))}\t{fmt_money(item.get('stop'))}"
        rows_html.append(
            "<tr data-ticket=\"" + escape(ticket) + "\">"
            f"<td>{index}</td><td><b>{escape(str(item.get('symbol')))}</b></td>"
            f'<td class="{side_cls}">{side_label}</td>'
            f"<td>{escape(str(item.get('grade')))}</td>"
            f"<td class='num'>{qty_text}</td>"
            f"<td class='num'>{fmt_money(item.get('price'))}</td>"
            f"<td class='num'>{fmt_money(item.get('stop'))}</td>"
            f"<td class='num'>{fmt_money(item.get('risk_amount'))}</td>"
            f"<td class='num'>{fmt_money(item.get('notional'))}</td>"
            f'<td><button type="button" class="copy" data-copy="' + escape(ticket) + '">复制</button></td>'
            "</tr>"
        )
    caps_html = (
        f'<div class="pf-caps"><b>预算裁剪</b><ul>{hits_html}</ul></div>' if hits_html else ''
    )
    table_head = (
        '<h3>今日可执行清单（按优先级，股数已按组合上限裁剪）</h3>'
        '<div class="pf-table-wrap"><table class="pf-table"><thead><tr>'
        '<th>#</th><th>代码</th><th>方向</th><th>评级</th><th>股数</th><th>参考价</th>'
        '<th>止损</th><th>单笔风险($)</th><th>名义($)</th><th>票据</th>'
        '</tr></thead><tbody>'
    )
    return (
        '<section class="pf" id="portfolio">'
        '<div class="pf-head"><h2>组合执行预算</h2>'
        '<div class="pf-actions"><button type="button" id="copy-all">复制全部票据</button>'
        '<button type="button" id="export-csv">导出 CSV</button></div></div>'
        f'<div class="pf-grid">{summary}</div>'
        + caps_html
        + table_head
        + "".join(rows_html)
        + '</tbody></table></div>'
        '<p class="note">票据格式：代码 / 方向 / 股数 / 参考价 / 止损，制表符分隔，可直接粘贴到表格或券商下单窗口。'
        '股数为按单笔风险预算与组合上限裁剪后的可执行数量；未列入的触发标的表示预算已用尽。</p>'
        '</section>'
    )


_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>美股前100投资决策面板</title>
<style>

  :root{
    --r-card:14px; --r-panel:12px;
    --shadow-card:0 1px 2px rgba(28,25,21,.05), 0 10px 26px -22px rgba(28,25,21,.45);
    --shadow-pop:0 18px 40px -28px rgba(28,25,21,.5);
    --grid-gap:12px;
  }
  body{background:
    radial-gradient(1200px 420px at 15% -10%, #fdfaf3 0%, rgba(253,250,243,0) 60%),
    var(--paper);}
  h1{font-size:29px; line-height:1.18; letter-spacing:-.012em; margin:0 0 4px;}
  .sub{color:var(--muted); font-size:14px; margin:0 0 14px;}
  .kicker{display:block; font-size:11px; letter-spacing:.09em; text-transform:uppercase;
    color:var(--muted); font-weight:700;}
  .meta{border-radius:var(--r-panel); background:linear-gradient(180deg,#fffdf8,#fbf7ef);}
  .meta dt{font-size:11px; letter-spacing:.05em; text-transform:uppercase;}
  .meta dd{font-size:12px; word-break:break-all;}
  .disclaimer{margin:0 0 14px; border-left:3px solid var(--mix);}

  .bar-inner{backdrop-filter:saturate(140%) blur(6px); background:rgba(246,243,236,.88);
    border-bottom:1px solid var(--line); padding:10px 0;}
  .controls{gap:8px;}
  input,select,button{box-shadow:0 1px 1px rgba(28,25,21,.04);}
  input#q{width:200px;}
  .seg{box-shadow:0 1px 1px rgba(28,25,21,.05);}
  .seg .mode.on,button.tab.on{background:var(--accent); border-color:var(--accent); color:var(--accent-ink);}
  .count{font-size:13px; padding-left:4px;}

  /* ── 首屏条 ── */
  .first{display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr)); gap:var(--grid-gap);
    margin:0 0 12px; align-items:start;}
  .first .box{border-top:3px solid transparent;}
  .first .box.hero{border-top-color:var(--accent);}
  .first .box{position:relative; padding:14px 16px; border-radius:var(--r-card);
    background:var(--card); box-shadow:var(--shadow-card); border:1px solid var(--line);}
  .first .box.hero{border-left:4px solid var(--accent);}
  .first .box b{font-size:24px; line-height:1.15; letter-spacing:-.01em;}
  .first .box span{font-size:12px; line-height:1.45; display:block; margin-top:2px;}
  .first ol{margin:8px 0 0; padding-left:16px; font-size:13px;}
  .first ol li{margin:3px 0; font-variant-numeric:tabular-nums;}
  .first .box.warn{border-left:4px solid var(--long);}

  /* ── 摘要 ── */
  .summary{display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr)); gap:var(--grid-gap); margin:0 0 12px;}
  .summary .box{padding:12px 14px; border-radius:var(--r-card); box-shadow:var(--shadow-card);}
  .summary b, .summary span, .pf-box b, .pf-box span{display:block;}
  .summary .box b{font-size:24px; line-height:1.1; margin-bottom:2px;}
  .summary .box span{font-size:12px; line-height:1.3;}

  /* ── 组合预算 ── */
  .pf{border-radius:var(--r-card); box-shadow:var(--shadow-card); padding:16px 18px 10px;
    background:linear-gradient(180deg,#fffdf8,#fffcf5);}
  .pf-head h2{font-size:20px; letter-spacing:-.01em;}
  .pf-grid{display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr)); gap:10px; margin:12px 0;}
  .pf-box{padding:10px 12px; border-radius:10px; background:#fbf7ef;}
  .pf-box b{font-size:19px;}
  .pf-caps{border-left:3px solid var(--mix);}
  .pf-table{width:100%; border-collapse:separate; border-spacing:0;}
  .pf-table th, .pf-table td{padding:8px 12px; border-bottom:1px solid #efeae0; text-align:left; white-space:nowrap;}
  .pf-table th{font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); font-weight:600;}
  .pf-table td.num{text-align:right; font-variant-numeric:tabular-nums;}
  .pf-table tbody tr:nth-child(even){background:#fdfaf3;}
  .pf-table .copy{padding:4px 12px;}

  /* ── 卡片 ── */
  .grid{display:grid; grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr)); gap:var(--grid-gap); margin-top:16px;}
  .card{position:relative; padding:14px 16px; border-radius:var(--r-card);
    box-shadow:var(--shadow-card); transition:box-shadow .18s ease, transform .18s ease, border-color .18s;}
  .card:hover{box-shadow:var(--shadow-pop); transform:translateY(-1px); border-color:#cfc7b7;}
  .card:focus-visible{outline:2px solid var(--accent); outline-offset:2px;}
  .card::before{content:""; position:absolute; inset:0 auto 0 0; width:3px; border-radius:14px 0 0 14px;
    background:var(--neutral);}
  .card.st-TREND_FRIENDLY::before{background:#0f766e;}
  .card.st-WEAK_TREND::before{background:#b7791f;}
  .card.st-RANGE_BOUND::before{background:#8792a2;}
  .card.st-EXTREME_RISK::before{background:var(--long);}
  .card.st-NEUTRAL::before{background:#b7b1a4;}
  .card .head b.sym{font-size:19px; letter-spacing:-.01em;}
  .badge{padding:2px 9px; font-size:11px; font-weight:600; letter-spacing:.01em;}
  .badge.gradeA{background:var(--long-deep);} .badge.gradeB{background:var(--long-mid);}
  .rows{margin:10px 0 0; gap:4px; font-size:13px;}
  .rows .kv{display:flex; justify-content:space-between; align-items:baseline; gap:12px;
    border-bottom:1px dotted #ece5d8; padding-bottom:3px;}
  .rows .kv:last-child{border-bottom:0;}
  .rows .kv span{font-size:12px;}
  .votes{gap:4px; margin-top:8px;}
  .votes .cell{min-width:52px; padding:3px 6px; border-radius:6px; font-size:11px; letter-spacing:.02em;}
  .detail{margin-top:12px; border-top:1px dashed var(--line);}
  .detail .grid2{gap:6px 20px;}
  .detail dt{font-size:11px; letter-spacing:.03em;}
  .detail dd{font-size:13px;}

  /* ── 状态徽标 ── */
  .chip{display:inline-flex; align-items:center; gap:6px; padding:2px 10px 2px 8px; border-radius:var(--r-pill);
    font-size:11px; font-weight:700; background:#eee9de; color:var(--muted); white-space:nowrap;}
  .chip i{width:7px; height:7px; border-radius:50%; background:currentColor; display:inline-block;}
  .chip.st-TREND_FRIENDLY{background:#e3f2ef; color:#0b5f57;}
  .chip.st-WEAK_TREND{background:#f8efd8; color:#8a5a12;}
  .chip.st-RANGE_BOUND{background:#eceef1; color:#4a5563;}
  .chip.st-EXTREME_RISK{background:#f7e2df; color:#8d2b1f;}
  .chip.st-NEUTRAL{background:#efede8; color:#6b665c;}
  .chip.na{background:#fff; border:1px dashed #c9c2b4; color:var(--muted); font-weight:600;}

  /* ── 表格 ── */
  .grid[hidden], .tablewrap[hidden]{display:none !important;}
  .tablewrap{box-shadow:var(--shadow-card); border-radius:var(--r-panel);}
  table.tbl{width:100%; border-collapse:separate; border-spacing:0; font-size:13px;}
  table.tbl thead th{padding:9px 12px; font-size:11px; letter-spacing:.06em; text-transform:uppercase;
    border-bottom:1px solid var(--line); box-shadow:0 1px 0 var(--line);}
  table.tbl th button{all:unset; cursor:pointer; color:inherit; font:inherit; letter-spacing:inherit;}
  table.tbl th button:focus-visible{outline:2px solid var(--accent); outline-offset:3px; border-radius:4px;}
  table.tbl tbody td{padding:9px 12px; border-bottom:1px solid #efeae0;}
  table.tbl tbody tr:nth-child(even) td{background:#fdfaf3;}
  table.tbl tbody tr:hover td{background:#f6f2e8;}
  table.tbl th:first-child, table.tbl td:first-child{box-shadow:1px 0 0 var(--line);}
  table.tbl td.num{font-variant-numeric:tabular-nums;}
  table.tbl td .why{color:var(--muted); font-size:12px; line-height:1.35;}

  .emptybox{border:1px dashed #d8d0c0; border-radius:var(--r-card); padding:22px 20px; background:#fffdf8;}
  .emptybox b{font-size:15px;}
  .emptybox ul{margin:8px 0 0; font-size:13px; columns:2; column-gap:24px;}
  .fail-list li{margin:2px 0;}

  @media (max-width:760px){
    h1{font-size:23px;}
    .first .box b{font-size:20px;}
    .summary .box b{font-size:22px;}
    .rows .kv{font-size:12px;}
  }
</style>
</head>
<body>
<div class="wrap">
  <h1>QQQ+SPY 前100 · 投资决策面板</h1>
  <p class="sub">今日可执行标的、触发距离与风险预算；点击卡片展开证据，或切到表格模式逐列排序。</p>
  <dl class="meta">%META%</dl>
  <p class="disclaimer">%DISCLAIMER%</p>
  %FIRSTSCREEN%
  <div class="summary" id="summary"></div>
  %PORTFOLIO%
  <div class="bar-inner">
    <div class="controls">
      <button type="button" class="tab on" data-zone="triggered">已触发</button>
      <button type="button" class="tab" data-zone="near">临近触发</button>
      <button type="button" class="tab" data-zone="watch">观察仓</button>
      <button type="button" class="tab" data-zone="all">全部</button>
      <input id="q" placeholder="搜索代码（前缀）" aria-label="搜索代码">
      <select id="fund"><option value="">全部基金</option><option>QQQ</option><option>SPY</option><option value="both">两边都有</option></select>
      <select id="dir"><option value="">全部方向</option><option value="long">多头</option><option value="short">空头</option><option value="none">无方向</option></select>
      <button type="button" id="adx" aria-pressed="false">只看 ADX≥25</button>
      <select id="status" aria-label="按数据状态筛选">
        <option value="">全部数据状态</option>
        <option value="executable">可执行</option>
        <option value="not_triggered">未触发</option>
        <option value="not_applicable">状态不适用</option>
        <option value="risk_blocked">风控拦截</option>
        <option value="no_data">无数据</option>
      </select>
      <button type="button" id="reset">清空筛选</button>
      <div class="seg" role="group" aria-label="视图模式">
        <button type="button" class="mode on" data-mode="cards" aria-pressed="true">卡片模式</button>
        <button type="button" class="mode" data-mode="table" aria-pressed="false">表格模式</button>
      </div>
      <span class="count" id="count"></span>
    </div>
  </div>
  <div class="grid" id="grid"></div>
  <div id="tablewrap" class="tablewrap" hidden></div>
  <h2>数据失败</h2>
  <ul id="fails" class="note fail-list"></ul>
  <h2>预热不足</h2>
  <ul id="incomplete" class="note fail-list"></ul>
</div>
<noscript><p class="empty" role="status">筛选和展开需要 JavaScript。组合执行清单不依赖脚本。</p></noscript>
<script>
const DATA = %DATA%;
const PF = DATA.portfolio || null;
const PF_BY = {};
if (PF) { (PF.allocations || []).forEach(item => { PF_BY[item.symbol] = item; }); }
const PF_REASON = {};
if (PF) {
  (PF.skipped || []).forEach(item => { PF_REASON[item.symbol] = "风控拦截：" + item.reason; });
  (PF.excluded || []).forEach(item => { if (!PF_REASON[item.symbol]) PF_REASON[item.symbol] = "风控拦截：" + item.reason; });
}
const FAMILY_LABELS = { turtle:"海龟", sma:"SMA", ema:"EMA", macd:"MACD" };
const REGIME_LABELS = { TREND_FRIENDLY:"趋势", WEAK_TREND:"弱趋势", RANGE_BOUND:"震荡", EXTREME_RISK:"极端风险", NEUTRAL:"中性" };
const EXIT_LABELS = { long_fast:"多头快退出 (10日低)", long_slow:"多头慢退出 (20日低)", short_fast:"空头快退出 (10日高)", short_slow:"空头慢退出 (20日高)" };
const state = { zone:"triggered", fund:"", dir:"", adx:false, q:"", open:"", mode:"cards",
  status:"", sort:{ key:"grade", dir:1 } };
const PREF_KEY = "decision";
Object.assign(state, loadPrefs(PREF_KEY));
function persistFilters(){
  savePrefs(PREF_KEY, { zone:state.zone, fund:state.fund, dir:state.dir, adx:state.adx,
    q:state.q, mode:state.mode, status:state.status, sort:state.sort });
}
const STATUS_LABELS = { executable:"可执行", not_triggered:"未触发", not_applicable:"状态不适用",
  risk_blocked:"风控拦截", no_data:"无数据" };
const HINTS = {
  close:"口径：前复权日线收盘；截止：数据截止日；来源：provider 字段；估算：否",
  regime:"口径：core/regime 五态分类（已确认状态）；截至：最后一根完成 bar；来源：decision.regime；估算：否",
  score:"口径：启发式状态得分 0–0.90，由强度余量与维度覆盖合成；不是胜率；估算：是",
  qty:"口径：floor(权益×risk_pct÷(2N))×状态系数，再按组合上限裁剪；来源：portfolio.allocations；估算：否",
  risk:"口径：股数×每股风险(收盘−止损)；来源：portfolio.allocations.risk_amount；估算：否",
  distance:"口径：收盘距触发通道的百分比，负值表示已越过；来源：decision.breakouts；估算：否",
  why:"口径：状态拦截码与组合裁剪原因；来源：decision.regime.blockers、portfolio.skipped/excluded；估算：否",
  adx:"口径：14 日 ADX；截至：最后一根完成 bar；来源：特征表；估算：否",
  atr:"口径：14 日 ATR 与 ATR 分位；来源：特征表；估算：否",
  valuation:"口径：SEC 基本面 × 收盘价；缺失或超过 168h 时显示不可用；来源：decision.valuation；估算：否"
};
function hintOf(key){ return HINTS[key] || ""; }

function votesOf(row){ const d = row.decision || {}; return d.family_votes || {}; }
function regimeOf(row){ return (row.decision || {}).regime || {}; }
function regimeLabel(row){ const r = regimeOf(row); return REGIME_LABELS[r.regime] || r.regime || "未判定"; }
function confidencePct(row){ const c = regimeOf(row).confidence; return typeof c === "number" ? Math.round(c * 100) + "%" : "—"; }
function statusChip(row){
  const r = regimeOf(row);
  const cls = "chip st-" + (r.regime || "NEUTRAL") + (r.applicable ? "" : " na");
  return '<span class="' + cls + '"><i></i>' + regimeLabel(row) + " " + confidencePct(row) + '</span>';
}
function moneyText(value){
  if (value === null || value === undefined) return "—";
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: 0 });
}
function entriesOf(row){ return (row.decision || {}).breakouts || []; }
function gradeOf(row){ return (row.decision || {}).rating ? row.decision.rating.grade : "NONE"; }
function dirOf(row){ const d = (row.decision || {}).rating; return d ? d.direction : null; }
function isTriggered(row){ return entriesOf(row).some(item => item.triggered); }
function isNear(row){
  if (isTriggered(row)) return false;
  return entriesOf(row).some(item => !item.triggered && item.distance_pct !== null && item.distance_pct > 0 && item.distance_pct <= 2);
}
function zoneOf(row){
  const grade = gradeOf(row);
  const strong = grade === "A" || grade === "B";
  if (isTriggered(row)) return strong ? "triggered" : "all";
  if (isNear(row)) return "near";
  return strong ? "watch" : "all";
}
function primaryEntries(row){
  const direction = dirOf(row);
  const side = direction === "short" ? "short" : "long";
  return entriesOf(row).filter(item => item.direction === side);
}
function minPositiveDistance(row){
  const values = entriesOf(row)
    .filter(item => !item.triggered && item.distance_pct !== null && item.distance_pct > 0)
    .map(item => item.distance_pct);
  return values.length ? Math.min.apply(null, values) : null;
}
function show(row){
  if (state.zone !== "all" && zoneOf(row) !== state.zone) return false;
  if (state.status && statusOf(row) !== state.status) return false;
  if (state.q && row.symbol.indexOf(state.q) !== 0) return false;
  if (state.fund === "both" && row.funds.indexOf(",") < 0) return false;
  if (state.fund && state.fund !== "both" && row.funds.indexOf(state.fund) < 0) return false;
  if (state.dir === "none" && dirOf(row) !== null) return false;
  if ((state.dir === "long" || state.dir === "short") && dirOf(row) !== state.dir) return false;
  if (state.adx && !(row.adx >= 25)) return false;
  return true;
}
function sortRows(rows){
  const zone = state.zone;
  return rows.slice().sort((a, b) => {
    if (zone === "triggered") return Math.abs(primaryDistance(a)) - Math.abs(primaryDistance(b));
    if (zone === "near") return (minPositiveDistance(a) ?? 1e9) - (minPositiveDistance(b) ?? 1e9);
    const sa = (a.decision || {}).rating ? (a.decision.rating.score || 0) : 0;
    const sb = (b.decision || {}).rating ? (b.decision.rating.score || 0) : 0;
    return sb - sa;
  });
}
function primaryDistance(row){
  const values = primaryEntries(row).filter(item => item.distance_pct !== null).map(item => item.distance_pct);
  return values.length ? Math.min.apply(null, values.map(Math.abs)) : 1e9;
}
function dirBadge(row){
  const direction = dirOf(row);
  if (direction === "long") return '<span class="badge dir-long">做多</span>';
  if (direction === "short") return '<span class="badge dir-short">做空</span>';
  return '<span class="badge dir-none">无方向</span>';
}
function gradeBadge(row){
  const grade = gradeOf(row);
  const cls = grade === "A" ? "gradeA" : grade === "B" ? "gradeB" : "";
  const score = (row.decision || {}).rating ? row.decision.rating.score : null;
  return '<span class="badge ' + cls + '">' + grade + (score === null ? "" : " " + score + "分") + '</span>';
}
function fmt(value){ return value === null || value === undefined ? "—" : value; }
function kv(label, value, hint){
  const attrs = hint ? ' title="' + hint + '" tabindex="0" class="has-hint"' : "";
  return '<div class="kv"><span' + attrs + '>' + label + '</span><b>' + value + '</b></div>';
}
function statusOf(row){ return row.status_kind || "no_data"; }
function qtyOf(row){ const item = PF_BY[row.symbol]; return item ? item.qty : 0; }
function riskOf(row){ const item = PF_BY[row.symbol]; return item ? item.risk_amount : 0; }
function votesHtml(row){
  const votes = votesOf(row);
  return '<div class="votes">' + Object.keys(FAMILY_LABELS).map(name => {
    const v = votes[name];
    return '<span class="cell ' + (v || "") + '" title="' + FAMILY_LABELS[name] + '">' + FAMILY_LABELS[name] + " " + (v === "long" ? "多" : v === "short" ? "空" : v === "conflict" ? "冲突" : "无") + '</span>';
  }).join("") + '</div>';
}
function primaryLines(row){
  const decision = row.decision || {};
  const direction = dirOf(row);
  if (direction === null) return kv("触发价 / 距离", "—（无方向）");
  const stops = decision.stops || {};
  const qty = (decision.suggested_qty || {})[direction];
  const exits = decision.exits || {};
  const lines = primaryEntries(row).map(item =>
    kv((direction === "long" ? "突破 " : "跌破 ") + item.period + " 日通道",
       fmt(item.level) + "（" + (item.triggered ? '<span class="' + (direction === "long" ? "多" : "空") + '">已触发</span>' : "差 " + fmt(item.distance_pct) + "%") + "）")
  ).join("");
  return lines
    + kv("止损价（" + (direction === "long" ? "下方" : "上方") + "）", fmt(direction === "long" ? stops.long : stops.short))
    + kv("目标价（最近" + (direction === "long" ? "阻力" : "支撑") + "）",
         fmt((decision.targets || {})[direction])
         + ((decision.risk_reward || {})[direction] != null ? "（" + fmt((decision.risk_reward || {})[direction]) + "R）" : ""))
    + kv("建议股数", fmt(qty))
    + kv("退出通道", fmt(direction === "long" ? exits.long_fast : exits.short_fast) + " / " + fmt(direction === "long" ? exits.long_slow : exits.short_slow));
}
function valuationText(row){
  const v = (row.decision || {}).valuation || {};
  if (!v.usable) return "不可用：" + (v.reason || "缺少基本面产物");
  const val = v.valuation || {};
  const margin = v.margin_of_safety_pct;
  return "PE " + fmt(val.pe) + " · PB " + fmt(val.pb)
    + " · 安全边际 " + (margin == null ? "—" : fmt(margin) + "%");
}
function detail(row){
  const decision = row.decision || {};
  const rating = decision.rating || {};
  const volatility = decision.volatility || {};
  const trend = decision.trend_quality || {};
  const volume = decision.volume || {};
  const entries = entriesOf(row).map(item =>
    kv(item.direction === "long" ? "做多触发 " + item.period + " 日高" : "做空触发 " + item.period + " 日低",
       fmt(item.level) + "（" + (item.triggered ? "已触发" : "距离 " + fmt(item.distance_pct) + "%") + "）")).join("");
  const exits = decision.exits || {};
  const channel = row.channel || {};
  const adjustments = (rating.quality_adjustments || []).length
    ? rating.quality_adjustments.join("、")
    : "无";
  return '<div class="detail">'
    + '<dl class="grid2">'
    + kv("原始 / 复权收盘", fmt(row.close) + " / " + fmt(row.adjusted_close))
    + kv("ADX · +DI / −DI", fmt(row.adx) + " · " + fmt(row.plus_di) + " / " + fmt(row.minus_di))
    + kv("ATR / ATR 分位", fmt(row.atr) + " / " + fmt(volatility.percentile) + "（" + (volatility.state || "—") + "）")
    + kv("相对量 / 确认", fmt(volume.relative_volume ?? row.relative_volume) + "（" + (volume.confirmed ? "≥1.5 确认" : "未确认") + "）")
    + kv("趋势质量 ADX 确认", trend.confirmed ? "确认" : "未确认（ADX " + fmt(trend.adx) + "）")
    + kv("质量调整", adjustments)
    + kv("估值（PE · PB · 安全边际）", valuationText(row), hintOf("valuation"))
    + kv("市场状态 / 状态得分", regimeLabel(row) + "（" + confidencePct(row) + (regimeOf(row).applicable ? "，适用" : "，不适用") + "）", hintOf("regime"))
    + kv("状态方向 / 仓位系数", fmt(regimeOf(row).direction) + " / " + fmt(regimeOf(row).position_scale))
    + kv("状态证据", (regimeOf(row).evidence || []).join("；") || "—")
    + kv("拦截原因", (regimeOf(row).blockers || []).join("、") || "无")
    + entries
    + kv(EXIT_LABELS.long_fast, fmt(exits.long_fast)) + kv(EXIT_LABELS.long_slow, fmt(exits.long_slow))
    + kv(EXIT_LABELS.short_fast, fmt(exits.short_fast)) + kv(EXIT_LABELS.short_slow, fmt(exits.short_slow))
    + kv("唐奇安 10 高/低", fmt(channel.high_10) + " / " + fmt(channel.low_10))
    + kv("唐奇安 20 高/低", fmt(channel.high_20) + " / " + fmt(channel.low_20))
    + kv("唐奇安 55 高/低", fmt(channel.high_55) + " / " + fmt(channel.low_55))
    + kv("MACD dif / dea / 柱", fmt(row.dif) + " / " + fmt(row.dea) + " / " + fmt(row.histogram))
    + kv("数据截止", fmt(row.as_of))
    + '</dl><p class="legend"><span><i style="background:#1c1915"></i>收盘</span><span><i class="swatch long"></i>MACD 柱 ≥ 0</span><span><i class="swatch short"></i>MACD 柱 &lt; 0</span></p><canvas id="c-' + row.symbol.replace(".", "_") + '" aria-label="最近10日收盘与MACD柱"></canvas></div>';
}
function drawTimeline(canvas, timeline){
  const ctx = fitCanvas(canvas, 260);
  const w = canvas.width, h = canvas.height;
  if (!timeline || !timeline.length) return;
  const closes = timeline.map(item => item.close).filter(v => v !== null);
  const hists = timeline.map(item => item.histogram).filter(v => v !== null);
  if (!closes.length) return;
  const min = Math.min.apply(null, closes), max = Math.max.apply(null, closes);
  const pad = 14, hist_h = 70;
  ctx.beginPath(); ctx.strokeStyle = C.ink; ctx.lineWidth = 3;
  timeline.forEach((item, i) => {
    if (item.close === null) return;
    const x = pad + i * (w - pad * 2) / Math.max(timeline.length - 1, 1);
    const y = h - hist_h - 8 - ((item.close - min) / Math.max(max - min, 1e-9)) * (h - hist_h - 24);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
  const hmax = Math.max.apply(null, hists.map(Math.abs).concat([1e-9]));
  const zero = h - 10;
  timeline.forEach((item, i) => {
    if (item.histogram === null) return;
    const x = pad + i * (w - pad * 2) / Math.max(timeline.length - 1, 1);
    const bh = Math.abs(item.histogram) / hmax * (hist_h - 12);
    ctx.fillStyle = item.histogram >= 0 ? C.long : C.short;
    ctx.fillRect(x - 4, item.histogram >= 0 ? zero - bh : zero, 8, bh);
  });
}
function renderSummary(){
  const rows = DATA.rows;
  const zones = { triggered: 0, near: 0, watch: 0 };
  rows.forEach(row => { const z = zoneOf(row); if (zones[z] !== undefined) zones[z] += 1; });
  const failed = DATA.failed.length;
  const incomplete = (DATA.incomplete || []).length;
  const total = rows.length;
  const rest = Math.max(0, total - zones.triggered - zones.near - zones.watch);
  const regime = (DATA.market || {}).market_regime || {};
  const gate = (DATA.market || {}).market_gate || {};
  const regimeName = REGIME_LABELS[gate.regime] || REGIME_LABELS[regime.dominant] || "未判定";
  const regimeDetail = Object.keys(regime.counts || {}).map(function (key) {
    return (REGIME_LABELS[key] || key) + " " + regime.counts[key];
  }).join(" · ");
  const confidence = typeof regime.mean_confidence === "number"
    ? " · 状态得分均值 " + Math.round(regime.mean_confidence * 100) + "（启发式，非胜率）" : "";
  const capText = typeof gate.cap_scale === "number" ? " · 仓位上限 " + gate.cap_scale : "";
  document.getElementById("summary").innerHTML =
    '<div class="box" title="' + regimeDetail + '"><b>' + regimeName + '</b><span>市场总开关'
      + (regimeDetail ? "（" + regimeDetail + "）" : "") + capText + confidence + '</span></div>'
    + '<div class="box"><b>' + zones.triggered + '</b><span>已触发（A/B 级，可执行）</span></div>'
    + '<div class="box"><b>' + zones.near + '</b><span>临近触发（≤2%）</span></div>'
    + '<div class="box"><b>' + zones.watch + '</b><span>观察仓（A/B 级未触发）</span></div>'
    + '<div class="box"><b>' + rest + '</b><span>其余（未评级/未触发）</span></div>'
    + '<div class="box"><b>' + total + '</b><span>标的合计</span></div>'
    + '<div class="box' + (failed ? " warn" : "") + '"><b>' + failed + (failed ? ' <span class="flag">异常</span>' : '') + '</b><span>数据失败</span></div>'
    + '<div class="box"><b>' + incomplete + '</b><span>预热不足</span></div>';
}
function render(){
  const rows = sortRows(DATA.rows.filter(show));
  document.getElementById("count").textContent = rows.length + " / " + DATA.rows.length;
  persistFilters();
  const grid = document.getElementById("grid");
  const tablewrap = document.getElementById("tablewrap");
  const tableMode = state.mode === "table";
  grid.hidden = tableMode;
  tablewrap.hidden = !tableMode;
  if (tableMode) { renderTable(rows); return; }
  grid.innerHTML = rows.length ? rows.map(row => {
    const open = state.open === row.symbol;
    return '<div class="card st-' + (regimeOf(row).regime || "NEUTRAL") + '" data-s="' + row.symbol + '" tabindex="0" role="button" aria-expanded="' + open + '">'
      + '<div class="head"><b class="sym">' + row.symbol + '</b>' + dirBadge(row) + gradeBadge(row)
      + statusChip(row)
      + '<span class="badge">' + row.funds + '</span>'
      + ((row.adx >= 25) ? '<span class="badge hot">强趋势</span>' : '')
      + ((row.relative_volume >= 1.5) ? '<span class="badge hot">放量</span>' : '')
      + ((PF_BY[row.symbol] && PF_BY[row.symbol].capped) ? '<span class="badge hot">组合裁剪</span>' : '')
      + (!row.warmup_ok ? '<span class="badge hot">预热不足</span>' : '')
      + '</div>'
      + '<div class="rows">' + kv("收盘", fmt(row.close)) + primaryLines(row) + '</div>'
      + votesHtml(row)
      + (open ? detail(row) : '')
      + '</div>';
  }).join("") : emptyBox(rows);
  rows.forEach(row => {
    if (state.open !== row.symbol) return;
    const canvas = document.getElementById("c-" + row.symbol.replace(".", "_"));
    if (canvas && row.timeline10) {
      drawTimeline(canvas, row.timeline10);
      bindChartTip(canvas, ["收盘", "MACD柱"], [row.timeline10.map(item => item.close), row.timeline10.map(item => item.histogram)]);
    }
  });
  bindActivate(grid, ".card", card => {
    state.open = state.open === card.dataset.s ? "" : card.dataset.s;
    render();
  });
}

const COLUMNS = [
  { key:"symbol", label:"代码", hint:"", sort:r => r.symbol, cell:r => '<b>' + r.symbol + '</b>' },
  { key:"regime", label:"状态（得分）", hint:"regime", sort:r => regimeOf(r).regime || "",
    cell:r => statusChip(r) },
  { key:"grade", label:"评级", hint:"", sort:r => gradeOf(r), cell:r => gradeOf(r) },
  { key:"dir", label:"方向", hint:"", sort:r => dirOf(r) || "",
    cell:r => dirOf(r) === "long" ? "做多" : dirOf(r) === "short" ? "做空" : "无" },
  { key:"distance", label:"触发距离", hint:"distance", sort:r => primaryDistance(r),
    cell:r => distanceText(r) },
  { key:"qty", label:"建议股数", hint:"qty", sort:r => qtyOf(r), cell:r => String(qtyOf(r)) },
  { key:"risk", label:"1N 风险($)", hint:"risk", sort:r => riskOf(r),
    cell:r => moneyText(riskOf(r)) },
  { key:"why", label:"拦截原因", hint:"why", sort:r => whyOf(r),
    cell:r => '<span class="why">' + (whyOf(r) || "—") + '</span>' }
];
function distanceText(row){
  const values = primaryEntries(row).filter(item => item.distance_pct !== null);
  if (!values.length) return "—";
  const item = values.reduce((a, b) => Math.abs(a.distance_pct) <= Math.abs(b.distance_pct) ? a : b);
  return (item.triggered ? "已触发 · " : "") + item.distance_pct + "%";
}
function whyOf(row){
  const kind = statusOf(row);
  if (kind === "no_data") return "缺 bar / 预热不足 / 指标不可用";
  if (kind === "not_applicable") {
    const blockers = regimeOf(row).blockers || [];
    return blockers.length ? blockers.join("、") : "状态系数为 0";
  }
  if (kind === "risk_blocked") return PF_REASON[row.symbol] || "组合风控裁剪";
  const item = PF_BY[row.symbol];
  if (item && item.capped) return "组合上限裁剪：" + item.suggested_qty + " → " + item.qty;
  return "—";
}
function renderTable(rows){
  const sorted = rows.slice().sort((a, b) => {
    const col = COLUMNS.find(item => item.key === state.sort.key) || COLUMNS[0];
    const left = col.sort(a), right = col.sort(b);
    const cmp = typeof left === "number" && typeof right === "number"
      ? left - right : String(left).localeCompare(String(right), "zh-Hans-CN");
    return cmp * (state.sort.dir || 1);
  });
  const head = COLUMNS.map(col =>
    '<th data-k="' + col.key + '" aria-sort="none"' + (col.hint ? ' title="' + hintOf(col.hint) + '"' : '') +
    '><button type="button" data-sort="' + col.key + '">' + col.label +
    (state.sort.key === col.key ? (state.sort.dir === 1 ? " ▲" : " ▼") : "") + '</button></th>'
  ).join("");
  const body = sorted.map(row => '<tr>' + COLUMNS.map(col =>
    '<td' + (col.key === "qty" || col.key === "risk" ? ' class="num"' : '') + '>' + col.cell(row) + '</td>'
  ).join("") + '</tr>').join("");
  const wrap = document.getElementById("tablewrap");
  wrap.innerHTML = sorted.length
    ? '<table class="tbl"><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table>'
    : emptyBox(rows);
  wrap.querySelectorAll("th").forEach((th, index) => {
    th.dataset.k = COLUMNS[index].key;
    const button = th.querySelector("button");
    if (button) button.addEventListener("click", () => {
      const key = button.dataset.sort;
      state.sort = { key: key, dir: state.sort.key === key ? -state.sort.dir : 1 };
      render();
    });
  });
  setAriaSort(Array.from(wrap.querySelectorAll("th")), state.sort.key, state.sort.dir < 0);
}
function emptyBox(rows){
  const counts = { executable:0, not_triggered:0, not_applicable:0, risk_blocked:0, no_data:0 };
  DATA.rows.forEach(row => { const kind = statusOf(row); if (counts[kind] !== undefined) counts[kind] += 1; });
  const lines = Object.keys(STATUS_LABELS).map(key =>
    '<li>' + STATUS_LABELS[key] + '：' + counts[key] + ' 条' +
    (key === "no_data" ? '（见下方失败与预热清单）' : '') + '</li>').join("");
  return '<div class="emptybox" role="status"><b>当前筛选下没有可显示的标的</b>'
    + '<p class="note">全量 ' + DATA.rows.length + ' 条按数据状态分布：</p><ul>' + lines + '</ul>'
    + '<p class="note">四类空态由快照字段 status_kind 判定，页面不做二次推断。</p></div>';
}

bindButtonGroup(".tab", btn => { state.zone = btn.dataset.zone; render(); });
bindButtonGroup(".mode", btn => { state.mode = btn.dataset.mode; render(); });
document.getElementById("status").addEventListener("change", e => { state.status = e.target.value; render(); });
document.getElementById("q").addEventListener("input", e => { state.q = e.target.value.trim().toUpperCase(); render(); });
document.getElementById("fund").addEventListener("change", e => { state.fund = e.target.value; render(); });
document.getElementById("dir").addEventListener("change", e => { state.dir = e.target.value; render(); });
document.getElementById("adx").addEventListener("click", e => { state.adx = !state.adx; togglePressed(e.target, state.adx); render(); });
document.getElementById("reset").addEventListener("click", () => {
  Object.assign(state, { fund:"", dir:"", adx:false, q:"", open:"", status:"" });
  document.getElementById("q").value = "";
  document.getElementById("fund").value = "";
  document.getElementById("dir").value = "";
  document.getElementById("status").value = "";
  const adx = document.getElementById("adx");
  adx.classList.remove("on"); adx.setAttribute("aria-pressed", "false");
  render();
});
renderList(document.getElementById("fails"), DATA.failed, item => "<li>" + item.symbol + "（" + item.funds + "）：" + item.error + "</li>");
renderList(document.getElementById("incomplete"), DATA.incomplete || [], item => "<li>" + item.symbol + "：" + item.bar_count + " 根，" + item.reason + "，预热不足</li>");
function copyText(text){
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
  }
  return Promise.resolve(fallbackCopy(text));
}
function fallbackCopy(text){
  const area = document.createElement("textarea");
  area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
  document.body.appendChild(area); area.select();
  try { document.execCommand("copy"); } finally { document.body.removeChild(area); }
}
document.querySelectorAll(".pf-table .copy").forEach(button => button.addEventListener("click", () => {
  copyText(button.dataset.copy || "");
  const label = button.textContent; button.textContent = "已复制";
  setTimeout(() => { button.textContent = label; }, 1200);
}));
const copyAll = document.getElementById("copy-all");
if (copyAll) copyAll.addEventListener("click", () => {
  const rows = (PF && PF.allocations) || [];
  const header = "代码\t方向\t股数\t参考价\t止损";
  const body = rows.map(item => [item.symbol, item.side === "long" ? "做多" : "做空", item.qty, item.price, item.stop].join("\t"));
  copyText([header].concat(body).join("\\n"));
});
const exportCsv = document.getElementById("export-csv");
if (exportCsv) exportCsv.addEventListener("click", () => {
  const rows = (PF && PF.allocations) || [];
  const head = ["symbol","side","grade","qty","suggested_qty","price","stop","risk_amount","notional","funds"];
  const lines = [head.join(",")].concat(rows.map(item => head.map(key => {
    const value = item[key];
    return value === null || value === undefined ? "" : String(value);
  }).join(",")));
  const blob = new Blob(["\\ufeff" + lines.join("\\n")], {type:"text/csv;charset=utf-8"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "美股前100可执行清单_" + (DATA.as_of || "latest") + ".csv";
  document.body.appendChild(link); link.click(); document.body.removeChild(link);
  URL.revokeObjectURL(link.href);
});
renderSummary();
function syncControls(){
  document.getElementById("q").value = state.q;
  document.getElementById("fund").value = state.fund;
  document.getElementById("dir").value = state.dir;
  togglePressed(document.getElementById("adx"), state.adx);
  Array.from(document.querySelectorAll(".tab")).forEach(tab => {
    const on = tab.dataset.zone === state.zone;
    tab.classList.toggle("on", on);
    tab.setAttribute("aria-pressed", String(on));
  });
  Array.from(document.querySelectorAll(".mode")).forEach(btn => {
    const on = btn.dataset.mode === (state.mode || "cards");
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-pressed", String(on));
  });
  const status = document.getElementById("status");
  if (status) status.value = state.status || "";
}
["tab", "mode"].forEach(sel => {
  Array.from(document.querySelectorAll("." + sel)).forEach(btn => {
    btn.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); btn.click(); }
    });
  });
});
syncControls();
installBackToTop();
render();
onResize(render);
</script>
</body>
</html>
"""