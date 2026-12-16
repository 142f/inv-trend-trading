"""Skeleton preview page for the rebuilt static station.

The preview exercises every shared asset (tokens, CSS components, ECharts,
theme toggle and hash router) without any business payload.  Any chart data
used here is explicitly labelled synthetic and is never treated as market data.
"""

from __future__ import annotations

import inv_trend.observability.静态展示._shared.components as c
from .manifest import SKELETON_ID, SKELETON_TITLE, NAV_ORDER, ROUTES
from .shell import embed_json, render_shell


def render_skeleton_page(*, inline_assets: bool = True) -> str:
    """Return a self-contained preview of the station design system."""

    badges = (
        c.badge("上涨（红）", "up")
        + " "
        + c.badge("下跌（绿）", "down")
        + " "
        + c.badge("警告", "warn")
        + " "
        + c.badge("中性")
    )
    kv = c.kv({"字体": "系统字体栈 + 等宽数字", "断点": "480 / 768 / 1024 / 1280", "主题": "浅色 / 深色"})
    table = c.table(
        ("代码", "状态", "数值"),
        (("DEMO", "上涨", "1.00"), ("SAMPLE", "下跌", "-0.50")),
        numeric_columns=(2,),
        caption="组件表格示例（合成占位，非行情）",
    )
    chart = c.chart_mount(
        "skeleton-chart",
        "ECharts 容器示例 · 合成演示波形，非行情数据",
        height=260,
    )
    route_list = c.kv({name: label for name, (label, _) in ROUTES.items()})

    body = (
        c.alert("骨架预览：以下内容仅用于验证设计系统，所有数值均为合成占位，不构成行情或投资建议。")
        + '<div class="grid">'
        + c.card("语义色与徽章", badges)
        + c.card("排版与间距", kv)
        + c.card("路由注册表", route_list)
        + "</div>"
        + "<h2>数据表格</h2>"
        + table
        + "<h2>图表容器</h2>"
        + chart
        + "<h2>路由出口</h2>"
        + c.outlet()
    )
    page_script = (
        "var routeLabels = " + embed_json({name: ROUTES[name][0] for name in NAV_ORDER}) + ";\n"
        "Object.keys(routeLabels).forEach(function(name){\n"
        "  Station.router.register(name, function(param, node){\n"
        "    node.textContent = routeLabels[name] + '：路由已就绪（骨架预览，暂无业务数据）。';\n"
        "  });\n"
        "});\n"
        "var demoTicks = ['T1','T2','T3','T4','T5','T6','T7','T8'];\n"
        "var demoWave = [1,2,1.4,2.6,2.1,3.2,2.4,3.0];\n"
        "Station.chart(document.getElementById('skeleton-chart'), {\n"
        "  animation:false, aria:{enabled:true, label:{description:'合成演示波形，非行情数据'}},\n"
        "  xAxis:{type:'category', data:demoTicks}, yAxis:{type:'value'},\n"
        "  series:[{type:'line', data:demoWave, name:'合成演示', showSymbol:false}]\n"
        "});\n"
    )
    return render_shell(
        title=SKELETON_TITLE,
        page_id=SKELETON_ID,
        body=body,
        data={"demo": True, "note": "合成占位，非行情数据"},
        meta={"provider": "—", "data_cutoff": "—", "generated_at": "—"},
        current="overview",
        inline_assets=inline_assets,
        page_script=page_script,
    )
