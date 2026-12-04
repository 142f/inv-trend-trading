# frontend · 行情终端（只读）

全新前端实现，与仓库既有 `src/inv_trend/observability/静态展示/` 无任何代码或样式耦合。

## 结构

```
index.html              入口：仅加载 app/main.js 与 app/styles/*
app/main.js             启动：主题 → GET /api/meta → hash 路由分发 → 快捷键 / 帮助浮层
app/core/               constants.js http.js format.js store.js router.js watchlist.js watchlist-actions.js
                        dom.js prefs.js perf.js virtual-list.js benchmark.js
app/components/         app-header.js quote-table.js search-box.js freshness-badge.js data-strip.js kline-chart.js
                        sparkline.js score-bar.js indicator-groups.js states.js shortcuts.js help-dialog.js
app/pages/              overview.js detail.js kline.js watchlist.js search.js
app/charts/             indicator-math.js kline-options.js chart-theme.js sparkline.js（全部为纯函数）
app/styles/             tokens.css base.css layout.css components.css
app/vendor/             echarts.min.js（离线复用，不引入 CDN）
tests/                  node --test 用例 + dom-shim.mjs
```

## 页面与路由

| 路由 | 页面 | 关键能力 |
| --- | --- | --- |
| `#/overview` | 行情总览 | 指数卡片（振幅/成交额/近 5 日走势）、全市场行情表（排序/筛选/数据条）、数据条 |
| `#/stock/<market>/<symbol>` | 个股详情 | 报价头、关键指标、52 周位置、近 60 日走势、指标分组通过率、趋势评分刻度条、数据缺口 |
| `#/kline/<market>/<symbol>` | K 线与指标 | 周期、叠加指标、图例开关、十字光标读数、缺口色带 |
| `#/watchlist` | 自选股 | 分组、拖拽/按钮排序、批量删除、相对强弱 |
| `#/search?q=` | 搜索 | 命中高亮、市场与最近价、关键字同步到链接 |

视图状态同步到 hash query（`market/sort/dir`、`period/ind`、`group`、`q`、`theme`），并写入 `行情终端:v2:<页面>:<项>`。

## 约定

- 所有网络请求只经 `core/http.js`（超时 / 重试 / 错误归一）；页面不得直接 `fetch`。
- NULL 一律渲染为 `—`（`core/format.js`），禁止补零或猜测值；失败用 `error-box` 显性呈现。
- 颜色/间距/字体只允许引用 `styles/tokens.css` 的令牌；图表配色运行时读取令牌。
- 图表配置由 `charts/*` 纯函数产出，组件只负责挂载、尺寸自适应与销毁。
- 绝对时间统一 `Asia/Shanghai` 并标注 `UTC+8`；涨跌色始终伴随符号 ▲/▼/–。

## 运行与测试

```powershell
.venv\Scripts\python.exe -m uvicorn inv_trend.webapi.app:app --host 127.0.0.1 --port 8021
node --test frontend/tests/
```

浏览器要求：支持 ES Modules、CSS `color-mix()`、`backdrop-filter`、`ResizeObserver`（Chrome/Edge 111+、Safari 16.4+）。

## 视觉核验

`.screenshots/v2/` 为 headless Chrome 截取的 20 张页面快照（5 页 × 亮/暗 × 1280/390），
`.screenshots/baseline/` 为改造前快照；改造记录见 `docs/前端改造记录_v2.md`。
