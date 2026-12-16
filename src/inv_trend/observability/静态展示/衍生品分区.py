"""行情总览页的"加密 / 衍生品"分区（与"美股"分区并列）。

规则（对应 REBUILD.md 第六节）：
* 同一区块里**并存**两套字段：现货（美股）与衍生品（Trafi 合约），列名分别标注，
  合约价永远不会被填进现货列，也不会被拿去画现货 K 线；
* 没有美股现货的标的（指数合约、纯加密）只在衍生品列有值，并标注"数据来源：OKX Trafi"
  与合约类型；
* 快照缺失时如实说明"未拉取本地快照"，不用模拟数据占位。
"""

from __future__ import annotations

from html import escape

from .公共 import fmt_money, fmt_pct


MARKET_TYPE_ORDER: tuple[str, ...] = (
    "us_equity_perp", "us_equity_future", "us_etf_perp", "us_etf_future",
    "us_index_perp", "us_index_future", "crypto_perp", "crypto_future",
    "unknown_perp", "unknown_future",
)

MARKET_TYPE_TITLES: dict[str, str] = {
    "us_equity_perp": "美股个股永续",
    "us_equity_future": "美股个股远期合约",
    "us_etf_perp": "美股 ETF 永续",
    "us_etf_future": "美股 ETF 远期合约",
    "us_index_perp": "美股指数永久/永续合约",
    "us_index_future": "美股指数远期合约",
    "crypto_perp": "加密永续",
    "crypto_future": "加密到期合约",
    "unknown_perp": "未归类合约",
    "unknown_future": "未归类远期合约",
}

PARTITION_CSS = """
.zone { margin: 22px 0 6px; }
.zone > h2 { margin: 0 0 4px; }
.zone .zone-note { margin: 0 0 10px; font-size: 12px; color: var(--muted); }
.spot-vs-deriv th.spot, .spot-vs-deriv td.spot { background: rgba(12,92,86,.05); }
.spot-vs-deriv th.deriv, .spot-vs-deriv td.deriv { background: rgba(138,90,18,.05); }
.badge { display: inline-block; padding: 1px 8px; border-radius: var(--r-pill); border: 1px solid var(--line); font-size: 12px; color: var(--muted); }
.badge.trafi { border-color: #8a5a12; color: #8a5a12; }
.badge.crypto { border-color: #0c5c56; color: #0c5c56; }
.gap-list { margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: var(--muted); }
"""


def _value(value, formatter=fmt_money) -> str:
    return escape(formatter(value)) if value is not None else '<span class="null">—</span>'


def _pct_value(value) -> str:
    if value is None:
        return '<span class="null">—</span>'
    text = fmt_pct(value)
    tone = "long" if float(value) > 0 else ("short" if float(value) < 0 else "mix")
    return '<span class="' + tone + '">' + escape(text) + "</span>"


def _volume(row: dict) -> str:
    base = row.get("vol_24h_base")
    contracts = row.get("vol_24h_contracts")
    if base is None and contracts is None:
        return '<span class="null">—</span>'
    parts = []
    if base is not None:
        parts.append(escape(fmt_money(base)) + " " + escape(str(row.get("code") or "")))
    if contracts is not None:
        parts.append(escape(fmt_money(contracts)) + " 张")
    return " / ".join(parts)


def _source_badge(row: dict) -> str:
    source = str(row.get("data_source") or "OKX Trafi")
    tone = "crypto" if source == "OKX" else "trafi"
    title = escape(str(row.get("contract_type") or ""))
    return '<span class="badge ' + tone + '" title="' + title + '">' + escape(source) + "</span>"


def _spot_cell(spot: dict | None, row: dict) -> tuple[str, str, str]:
    """现货（美股）三列：最新价 / 涨跌 / 截止日。缺失时说明原因。"""

    symbol = row.get("spot_symbol")
    if not symbol:
        return ('<span class="null">—（无美股现货）</span>', '<span class="null">—</span>',
                '<span class="null">—</span>')
    entry = (spot or {}).get(symbol)
    if not entry:
        return ('<span class="null">—（不在本次美股快照）</span>', '<span class="null">—</span>',
                '<span class="null">—</span>')
    price = entry.get("adjusted_close")
    if price is None:
        price = entry.get("close")
    return (_value(price), _pct_value(entry.get("change_pct")),
            escape(str(entry.get("as_of") or "—")))


def render_derivatives_partition(snapshot: dict | None, *, spot: dict | None = None,
                                 meta_note: str | None = None) -> str:
    """Render the second market partition (crypto / derivatives)."""

    head = '<section class="zone" id="zone-derivs"><h2>加密 / 衍生品</h2>'
    if not snapshot:
        note = meta_note or (
            "本页未找到本地快照 artifacts/okx_trafi/latest.json：先运行 "
            "scripts/OKX_Trafi同步_v1.py 拉取，接口未返回时不填模拟数据。"
        )
        return (head + '<p class="zone-note">' + escape(note) + "</p>"
                + '<p class="null">分区已就位，但数据未拉取，因此不做任何价格展示。</p></section>')

    rows = list(snapshot.get("rows") or [])
    counts = snapshot.get("counts") or {}
    us_total = counts.get("us_total")
    if us_total is None:
        us_total = sum(value for key, value in counts.items() if key.startswith("us_"))
    crypto_total = counts.get("crypto_total")
    if crypto_total is None:
        crypto_total = sum(value for key, value in counts.items() if key.startswith("crypto_"))
    generated = snapshot.get("generated_at_utc8") or "—"
    note_bits = [
        "数据来源：OKX Trafi（股票衍生品）与 OKX（加密永续）；市值排名来源 CoinGecko",
        "生成时点 " + str(generated) + "（UTC+8）",
        "共 " + str(len(rows)) + " 条合约：美股股票类 " + str(us_total)
        + "（个股永续 " + str(counts.get("us_equity_perp", 0))
        + " / 个股远期 " + str(counts.get("us_equity_future", 0))
        + " / ETF 永续 " + str(counts.get("us_etf_perp", 0))
        + " / ETF 远期 " + str(counts.get("us_etf_future", 0))
        + " / 指数 " + str(counts.get("us_index_perp", 0) + counts.get("us_index_future", 0)) + "）"
        + "；加密 " + str(crypto_total),
        "现货列一律美股现货口径，衍生品列为 Trafi 合约价；两套字段不混用",
    ]
    if meta_note:
        note_bits.append(meta_note)

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("market_type") or "unknown_perp"), []).append(row)

    body: list[str] = []
    for market_type in MARKET_TYPE_ORDER:
        bucket = grouped.get(market_type)
        if not bucket:
            continue
        bucket.sort(key=lambda item: (-(item.get("last") or 0.0), str(item.get("inst_id"))))
        body.append('<tr class="group"><th colspan="10">' + escape(MARKET_TYPE_TITLES[market_type])
                    + "（" + str(len(bucket)) + "）</th></tr>")
        for row in bucket:
            price, change, as_of = _spot_cell(spot, row)
            body.append(
                '<tr><td>' + escape(str(row.get("inst_id") or "—")) + "</td>"
                + '<td>' + escape(str(row.get("code") or "—")) + "</td>"
                + '<td>' + escape(str(row.get("market_type_label") or "—")) + "</td>"
                + '<td>' + _source_badge(row) + "</td>"
                + '<td class="num spot">' + price + "</td>"
                + '<td class="num spot">' + change + "</td>"
                + '<td class="num spot">' + as_of + "</td>"
                + '<td class="num deriv">' + _value(row.get("last")) + "</td>"
                + '<td class="num deriv">' + _pct_value(row.get("change_pct_24h")) + "</td>"
                + '<td class="num deriv">' + _volume(row) + "</td>"
                + '<td class="deriv">' + _pct_value(
                    None if row.get("funding_rate") is None else float(row["funding_rate"]) * 100.0) + "</td>"
                + '<td class="num deriv">' + _pct_value(row.get("basis_premium")) + "</td>"
                + '<td>' + escape(str(row.get("updated_at_utc8") or "—")) + "</td>"
                + '<td>' + escape(str(row.get("price_basis_label") or "—")) + "</td></tr>"
            )

    gaps = list(snapshot.get("gaps") or [])
    gap_html = ""
    if gaps:
        items = "".join(
            "<li>" + escape(str(gap.get("field") or "—")) + "：" + escape(str(gap.get("reason") or ""))
            + ("（" + escape(str(gap.get("note"))) + "）" if gap.get("note") else "") + "</li>"
            for gap in gaps[:20]
        )
        gap_html = ('<h3>已知缺口（接口未返回 / 未上线）</h3><ul class="gap-list">' + items + "</ul>")

    table = (
        '<div class="tablewrap" tabindex="0" aria-label="加密与衍生品行情表，列较多时可横向滚动">'
        '<table class="spot-vs-deriv"><caption class="zone-note">'
        "左三列为现货（美股）口径，其后为衍生品（Trafi 合约）口径；资金费率为本期费率，结算间隔由 "
        "fundingTime/nextFundingTime 现算；溢价为（最新价 − 指数价）/ 指数价。衍生品列全部按交易所字段计算，"
        "不参与美股 K 线"
        "</caption><thead><tr>"
        "<th>合约 / 交易对</th><th>代码</th><th>市场类型</th><th>数据来源</th>"
        '<th class="num spot">现货（美股）最新价</th><th class="num spot">现货涨跌</th><th class="num spot">现货截止日</th>'
        '<th class="num deriv">合约最新价</th><th class="num deriv">合约 24h 涨跌</th><th class="num deriv">24h 成交量</th>'
        '<th class="deriv">资金费率</th><th class="num deriv">溢价</th><th>更新时间（UTC+8）</th><th>口径</th>'
        "</tr></thead><tbody>" + "".join(body) + "</tbody></table></div>"
    )
    return (head + '<p class="zone-note">' + escape("；".join(note_bits)) + "</p>"
            + '<style>' + PARTITION_CSS + "</style>" + table + gap_html + "</section>")
