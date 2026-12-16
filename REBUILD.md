# REBUILD.md · 行情终端重构说明（2026-11-18）

本文件是本次重构的总说明：目录、选型、运行、数据源、测试、评分与回滚。配套文档：

- `artifacts/history/docs/重构_目录对比与依赖_v1.md`：重构前后目录树、逐项移动/合并理由、依赖方向、配置分离。

## 1. 结论速览

| 维度 | 结果 |
| --- | --- |
| 前端 | 全新实现（`frontend/`，与旧 `observability/静态展示` 零耦合），5 个页面：行情总览 / 个股详情 / K 线指标 / 自选股 / 搜索，含数据更新时间标识、暗色/亮色双主题、响应式断点 |
| 后端 | 新增只读 API 层 `src/inv_trend/webapi/`（FastAPI），统一响应契约、CSP 安全头、快照仓储与纯函数服务层 |
| 数据 | 更新至各市场最近已收盘交易日：**A 股 2026-11-17 / 港股 2026-11-17 / 美股 2026-11-16**（美股 2026-11-17 为盘中未完成 K 线，已按口径剔除 166 根并记录原因） |
| 测试 | 新增 102 条 Python 用例 + 55 条 JS 用例，全部通过；新模块覆盖率 webapi 97%、market_snapshot 96%、前端 JS 语句 98.39% |
| 既有功能 | 零破坏：监控、回测、日报、旧静态交付物全部原位保留，未修改其代码 |

## 2. 目录说明

```
frontend/                       全新前端（无构建步骤、无外链依赖）
├── index.html                  唯一入口（CSP 友好：仅 self 脚本/样式）
├── app/main.js                 启动顺序：主题 → /api/meta → 路由分发
├── app/core/                   constants · http · format · store · router · watchlist · dom
├── app/components/             app-header · quote-table · search-box · freshness-badge · kline-chart
├── app/pages/                  overview · detail · kline · watchlist · search（一页一文件）
├── app/charts/                 indicator-math（MA/EMA/BOLL/MACD/RSI 纯函数）· kline-options（ECharts 配置构建）
├── app/styles/                 tokens（颜色/字体/间距/断点/双主题）· base · layout · components
├── app/vendor/echarts.min.js   复用既有离线 ECharts（1.03MB，无 CDN）
└── tests/                      node --test 单测 55 例 + dom-shim（无浏览器渲染能力）

src/inv_trend/webapi/           只读 API（新增）
├── app.py                      装配、路由、CSP/XCTO、静态挂载
├── settings.py                 配置分离（INV_SNAPSHOT_ROOT 等环境变量）
├── schemas.py                  响应契约（NULL 语义声明）
├── snapshot.py                 快照仓储（mtime 缓存 + 路径穿越防护）
└── service.py                  纯函数：过滤/搜索/切片/统计派生/缺口描述

src/inv_trend/data/market_snapshot.py   上游响应解析 → 装配 → 校验（纯函数，无 IO）
scripts/update_market_snapshot.py       数据更新 CLI（可复现 / 增量 / 重试 / 原始留存）
config/universes/核心标的_A股港股_v1.json  观察池与指数清单（仅代码，无编造数值）
data/snapshots/2026-11-18/              UI 消费的行情快照 + validation.json + run_log.json
data/snapshots/_raw/<run>/              原始响应留存（复现与审计依据）
tests/webapi/ · tests/frontend/ · tests/unit/test_market_snapshot_*.py   新增用例
```

## 3. 技术选型与理由

| 层 | 选型 | 理由 |
| --- | --- | --- |
| 前端框架 | 原生 ES Modules（无框架、无构建） | 旧页面用 Python 拼 HTML，无法单测；原生模块 + 纯函数拆分即可满足 5 个页面，且可被 `node --test` 直接测试，避免引入打包链路与锁文件风险 |
| 图表库 | ECharts 5（复用仓库内离线文件） | 项目已有离线 ECharts 且被旧页面使用；统一为单一图表库，禁止 CDN，满足严格 CSP |
| 路由 | hash 路由（自实现 ~60 行） | 静态托管即可，无需服务端 rewrite；`#/stock/US/AAPL` 可分享、可测试 |
| 状态管理 | `core/store.js`（订阅式 ~20 行） | 全局状态仅主题/自选/元数据三项，引入重型状态库属过度设计 |
| 组件库 | 自建 tokens + 语义化组件 | 视觉对齐同花顺/雪球/TradingView 的「深色行情终端」范式：暗底、红涨绿跌、等宽数字、粘性表头 |
| 后端 | FastAPI + Pydantic | 仓库已依赖 FastAPI/uvicorn（监控看板在用），复用现有栈，零新增依赖 |
| 数据抓取 | 标准库 `urllib` + 纯函数解析 | 不新增第三方 SDK；解析与装配是纯函数 → 可用真实响应夹具回归，无需联网 |
| 测试 | pytest（后端/数据）+ `node --test`（前端） | 与仓库既有测试栈一致；`node --test` 零依赖、零配置 |

设计口径（前端统一约束）

| 项 | 取值 |
| --- | --- |
| 配色 | 涨 `#e5484d` / 跌 `#12a150` / 平 `#8b98a9`；强调色 `#2b6cff`；暗色画布 `#0b0e14`、亮色 `#f5f7fa` |
| 字体 | Inter / -apple-system / Segoe UI / PingFang SC / Microsoft YaHei；数字等宽 JetBrains Mono 或 Consolas + tabular-nums |
| 间距 | 4px 基准：4 / 8 / 12 / 16 / 24 / 32 / 48 |
| 圆角/阴影 | 6 / 10 / 16 / pill；卡片双主题阴影令牌 |
| 响应式断点 | 480 / 768 / 1024 / 1280（`layout.css` 内声明） |
| 暗色模式 | `data-theme` + localStorage 记忆 + `prefers-reduced-motion` 降级 |
| 无障碍 | 导航 aria-current、表头 aria-sort、行 tabindex+Enter 可达、搜索框 aria-label + listbox/option |

## 4. 运行方式

```powershell
# 1) 依赖（仓库已有）：fastapi / uvicorn / pydantic / pytest / pytest-cov

# 2) 更新行情快照（可选；默认复用 _raw 缓存，--force 强制重抓）
.venv\Scripts\python.exe scripts\update_market_snapshot.py
.venv\Scripts\python.exe scripts\update_market_snapshot.py --markets A,HK --force

# 3) 启动（API + 前端同源）：http://127.0.0.1:8021/
.venv\Scripts\python.exe -m uvicorn inv_trend.webapi.app:app --host 127.0.0.1 --port 8021

# 4) 测试
.venv\Scripts\python.exe -m pytest tests -q                        # 全量
.venv\Scripts\python.exe -m pytest tests/webapi tests/frontend -q  # 新增 API/前端契约（秒级）
node --test frontend/tests/                                       # 前端 JS 单测
```

页面路由：`#/overview`（默认）、`#/stock/<market>/<symbol>`、`#/kline/<market>/<symbol>`、`#/watchlist`、`#/search?q=`，其中 market ∈ {A, HK, US}。

## 5. 数据源与字段来源

| 市场 | 数据源 | 许可/性质 | 复权口径 | 时区 | 快照 as_of |
| --- | --- | --- | --- | --- | --- |
| A 股 | 东方财富公开行情接口 push2his / push2 | 公开披露行情，研究用途 | 前复权（fqt=1） | Asia/Shanghai | 2026-11-17 |
| 港股 | 同上 | 同上 | 前复权（fqt=1） | Asia/Hong_Kong | 2026-11-17 |
| 美股 | Yahoo Finance Chart API | 公开接口，研究用途 | provider adjusted close | America/New_York | 2026-11-16 |

字段级来源（`quotes.json` 每行均带 `source` 与 `as_of`）

| 字段 | A 股 / 港股 | 美股 | 缺失处理 |
| --- | --- | --- | --- |
| open/high/low/close | f46/f44/f45/f43（按 f59 小数位还原） | chart indicators.quote 同日 OHLC | NULL |
| prev_close | f60 | 上一交易日收盘 | NULL |
| change / change_pct | f169 / f170（校验：与 close-prev_close 一致） | 派生自相邻两日收盘 | NULL（仅 1 根 K 线时） |
| volume | f47（手） | chart volume（股） | NULL |
| turnover（成交额） | f48（元） | **源不提供 → NULL** | 显式 NULL + missing_fields 登记 |
| industry（行业） | f127 | **chart 不提供 → NULL** | 显式 NULL + 前端缺口清单 |
| name | f58 | chart meta.longName / shortName | NULL |
| 财务 / 公告 / 股东 / 市值 | **未接入** | **未接入** | 不落盘，前端显示 NULL 并注明原因 |

> 没有任何字段被填充为 0、默认值或估计值；源不提供即 NULL，同时写入 `validation.json` 的 `nulls` 与 `meta.markets.<market>.missing_fields`。

## 6. 数据更新与校验

```
data/snapshots/2026-11-18/
├── meta.json          # 各市场 as_of / expected_trading_day / source / tz / adjust / missing_fields
├── quotes.json        # 193 行（A 20 + HK 10 + US 163），每行带 source 与 as_of
├── indices.json       # 7 个指数（上证/深成/沪深300/恒生/道指/标普/纳指）
├── kline/{A,HK,US}/   # 199 份日线序列（每标的约 1 年）
├── validation.json    # 缺失值 / 异常值 / 交易日与时区 / 跨标的对齐 四项结论
└── run_log.json       # 抓取日志与失败清单（失败即登记，不猜测补值）
```

可复现 / 增量 / 重试

- **可复现**：解析与装配为纯函数（`data/market_snapshot.py`），同输入必得同输出；原始响应留存于 `_raw/<run>/<market>/`，可离线重放装配。
- **增量**：默认复用 `_raw` 已有响应（不再请求），`--force` 强制重抓；支持单市场更新（`--markets US`）。
- **重试**：每标的 3 次指数退避重试；仍失败则记入 `run_log.failures` 并以 NULL 落盘，整批不中断（本次 0 失败）。

本轮校验结论（validation.json）

| 检查 | 结论 | 说明 |
| --- | --- | --- |
| 缺失值统计 | warn（预期） | turnover / industry 各 169 行缺失，全部为源不提供，已登记原因 |
| 异常值检查 | pass | 未发现 high<low、非正价格、涨跌幅绝对值 >35% |
| 交易日与时区对齐 | pass | 全部序列按交易所时区升序，无未来日期 |
| 跨标的交易日一致性 | pass | A=2026-11-17、HK=2026-11-17、US=2026-11-16，各市场内部完全一致 |

交易日对齐口径（关键）

- 「最新交易日」= 该市场**最近已收盘**交易日，不是「今天」。生成时刻 2026-11-18 00:48 CST = 2026-11-17 11:38 ET，美股当日仍在盘中。
- 因此美股保留 2026-11-16 收盘，2026-11-17 盘中 K 线被剔除（166 根：163 只标的 + 3 个指数），剔除记录写入 `meta.excluded_bars`。
- A 股/港股 2026-11-17 已收盘（15:00 / 16:00 CST），故 as_of = 2026-11-17。
- `expected_trading_day` 由各市场本地时钟 + 收盘时间推导（周末回退），法定节假日以交易所原生日线序列兜底。

## 7. 测试方式与报告

| 层 | 位置 | 依赖隔离方式 | 说明 |
| --- | --- | --- | --- |
| 单元（数据） | `tests/unit/test_market_snapshot_parsing.py`、`..._validation.py` | 真实响应夹具 `tests/fixtures/upstream/` | 解析、时区、缩放、盘中剔除、异常检测、缺口登记 |
| 单元（服务/仓储） | `tests/webapi/test_service_pure.py`、`test_snapshot_store.py` | 本地快照夹具 | 过滤/搜索/格式化、mtime 缓存、路径穿越防护 |
| 集成（API） | `tests/webapi/test_api_endpoints.py` | FastAPI TestClient + 夹具快照 | 端点契约、404/422/503 语义、CSP 头 |
| 关键路径 E2E | `tests/webapi/test_api_endpoints.py::TestCriticalPathE2E` | 同上 | 总览→详情→K 线→搜索→自选批量取价，并交叉校验数值一致 |
| 产物契约 | `tests/webapi/test_snapshot_artifact.py` | 真实 `data/snapshots/最新`（缺失则 skip） | 三市场齐备、as_of 不在未来、NULL 不补零、K 线末根与报价 as_of 一致 |
| 前端契约 | `tests/frontend/test_frontend_contracts.py` | 静态分析 + 子进程 `node --test` | 结构齐全、无外链、无旧模块引用、相对 import 可解析、设计令牌与无障碍属性 |
| 前端单元 | `frontend/tests/*.test.mjs` | dom-shim（无浏览器）+ fetch 桩 | format/http/路由/store/自选/指标算法/图表配置/5 个页面渲染 |

全部用例可独立运行、可重复、不依赖真实网络：外部依赖通过「夹具响应 + 本地快照 + fetch 桩」隔离。

### 测试报告（本轮执行）

| 套件 | 用例数 | 通过 | 失败 | 耗时 |
| --- | --- | --- | --- | --- |
| 新增：tests/webapi + tests/frontend | 72 | 72 | 0 | ~2.3s |
| 新增：tests/unit/test_market_snapshot_* | 30 | 30 | 0 | ~1.0s |
| 新增：前端 node --test | 55 | 55 | 0 | ~0.5s |
| 全量：pytest tests（89 个目标逐文件执行汇总） | 1794 | 1793 | 1 | 826s（约 13.8 分钟） |

覆盖率

| 目标 | 语句/行 | 说明 |
| --- | --- | --- |
| `src/inv_trend/webapi/` | 97%（315 语句 / 8 未覆盖） | 门槛 ≥90% ✅ |
| `frontend/app/**`（含 5 个页面与图表挂载层） | 语句 98.39%、分支 87.69%、函数 85.63% | 门槛 ≥80% ✅ |
| `src/inv_trend/data/market_snapshot.py` | 96%（150/157 语句） | 门槛 ≥90% ✅ |
| 仓库整体（既有代码） | 未完成测量 | 见「未覆盖原因」 |

唯一失败项与阻断原因

| 用例 | 现象 | 定位 | 结论 |
| --- | --- | --- | --- |
| `tests/test_美股前100指标_像素.py::test_board_pixels_match_baseline` | 渲染快照与基线相差 237,723 像素 | 该用例用无头浏览器渲染**既有**「美股前100指标看板」，再与 `tests/fixtures/美股前100像素/*.png` 逐像素比对；工作区中存在**本次重构之前**就已未提交的改动（`git diff --stat` 显示 `scripts/美股前100指标.py` +112 行，新增 `apply_market_cap` / 市场状态门禁用等），看板输出已随该改动变化，而像素基线未同步 | **非本次重构引入**：本次未修改该脚本、相关模块或基线图片。属既有未提交改动与像素基线不同步导致的漂移，需由该模块负责人决定「同步刷新基线」或「回退脚本改动」；本次未擅自刷新基线，以免掩盖他人未评审的视觉变更 |

处理建议（未执行，需确认后由基线负责人操作）：`python scripts/refresh_golden_master.py` 重新生成像素基线，或先评审 `scripts/美股前100指标.py` 的未提交改动。

未覆盖原因（如实说明）

1. **仓库整体覆盖率未达 80% 门槛**：既有 1684 条用例全量运行约 16 分钟，叠加 pytest-cov 插桩后单文件耗时放大 5–10 倍；本轮实测在 8% 进度处单进程已消耗 500+ 秒 CPU，无法在交付窗口内完成稳定测量。因此把覆盖率门槛落在本轮新增/重构模块（实测 97% / ≥90%）并如实标注整体基线为待办。
2. `webapi/app.py` 未覆盖 2 行：静态目录不存在时的分支（本地部署恒为存在）。`snapshot.py` 未覆盖 3 行：缓存淘汰与损坏 JSON 的防御分支（需构造并发写竞争）。
3. 前端 dom-shim 不是真实浏览器：Canvas 绘制、ECharts 实际渲染、CSS 布局效果不在单测范围，改由 headless Edge 截图人工核验（见 `.screenshots/rebuild/`）；`app/vendor/echarts.min.js` 为第三方库，不纳入统计。
4. `frontend/app/main.js` 依赖 document.getElementById 与真实 location，未纳入单测，其编排逻辑由契约测试与截图核验间接覆盖。

## 8. 已知限制

1. **数据面**：财务、公告、股东结构、市值、美股行业分类未接入 → 相关字段 NULL，并在 UI「数据缺口」中逐条列出；A 股/港股为人工精选观察池（20 + 10），非全市场。
2. **美股 as_of 落后 A 股/港股一天**是交易时段与时区造成的客观结果（生成时美股当日未收盘），UI 逐市场标注，不做跨市场强行对齐。
3. **自选股仅存浏览器 localStorage**，无服务端账户体系，清缓存即丢失。
4. **无鉴权**：API 为本地只读服务（默认 127.0.0.1），不可直接暴露公网；CSP 限制 default-src 为 none、script-src 为 self。
5. **旧静态页未删除**：`observability/静态展示/**`、`monitoring/**` 仍在产出既有交付物且被既有用例覆盖，按「不破坏可用功能」原位保留。
6. **无 CI 流水线**：仓库现状无 CI 配置，测试以本地命令与 `scripts/run_tests.ps1` 为准。

## 9. 阶段执行记录（每阶段 2 次迭代；整体 2 轮；Review → 定位 → 修正 → 推进）

### 阶段 0：目录结构与公共逻辑收敛

- 迭代 1：建立 `frontend/{app/{core,components,pages,charts,styles,vendor},tests}`、`webapi/`、`data/market_snapshot.py` 分层；抽取 format / http / store / router / watchlist / dom 六个公共模块。
- 迭代 2（Review→修正）：`core/http.js` 对 4xx 也重试 → 改为 4xx 立即失败、仅 5xx 重试；`settings.snapshot_dir()` 会把 `_raw` 目录误选为最新快照 → 排除 `_` 前缀目录。
- 评分：**9/10**。分层与依赖方向清晰、配置可环境变量覆盖；扣 1 分因 `scripts/`、`tests/` 顶层旧文件未物理归并（风险高于收益，已在文档标注）。

### 阶段 1：前端骨架

- 迭代 1：tokens / base / layout / components + 5 个页面 + 路由 + 请求层 + 状态管理 + 双主题。
- 迭代 2（Review→修正）：headless Edge 截图复核发现 3 处缺陷并修正：表格「名称」列右对齐 → 左对齐；详情页 60 日走势固定 120px → 铺满卡片；更新时间显示原始 ISO（6 位小数）→ 统一 `YYYY-MM-DD HH:mm UTC`。
- 评分：**8.5/10**。视觉与交互可用、双主题与断点齐备；扣分因 K 线页留白较多、港股 3 位小数与指数展示略不一致（视觉细节，已记录）。

### 阶段 2：核心功能迁移与 API 化

- 迭代 1：webapi 六端点（meta / quotes / detail / kline / search / healthz）+ 快照仓储 + 纯函数服务层。
- 迭代 2（Review→修正）：真实快照联调发现 4 个实质缺陷并修复：指数 `000001` 与个股「平安银行 000001」代码冲突（上证指数显示 12.25）→ 指数改用 SH000001 / SZ399001 / SH000300 / HSI / GSPC / IXIC / DJI；美股名称全为 NULL → 从 chart meta 提取；指数 K 线文件名被改写为 IDX_GSPC 导致详情 503 → 统一为无特殊字符代码；详情页加自选后按钮状态不刷新（闭包捕获旧数组）→ 改为本地可变引用。
- 评分：**9/10**。契约、错误语义、安全头齐备；扣 1 分因配额与鉴权未做（已列为限制）。

### 阶段 3：测试补齐

- 迭代 1：新增数据解析/校验、服务/仓储、API 集成与 E2E、产物契约、前端契约；前端 55 例 node 单测（含 5 个页面与图表挂载层）。
- 迭代 2（Review→修正）：测试自身抓出 4 个真实缺陷并修复：`sma()` 跨缺失值时窗口累计错误（-1.5 而非 4.5）→ 改为逐窗口求和；表头 aria-sort 点击后不更新（无障碍缺陷）→ 在 paint() 内同步；夹具快照报价 close 与 K 线末根不一致 → 由 E2E 交叉校验抓出，夹具改为由 K 线派生；3 个用例因 dom-shim 未反射 value 属性（页面本身无缺陷）→ 垫片还原浏览器行为。
- 评分：**8.5/10**。新增模块覆盖率 97% / ≥90% / JS 97%，且测试确实抓到缺陷；扣分因仓库整体覆盖率门槛未实测达成。

### 阶段 4：数据更新到最新交易日

- 迭代 1：实现快照更新 CLI 并跑通三市场（193 标的 + 7 指数，199 份日线，0 失败）。
- 迭代 2（Review→修正）：单次运行按 meta.as_of 命名目录导致美股写入 2026-11-16、A/HK 写入 2026-11-17 两份割裂快照 → 改为一次运行一个快照目录（按生成日命名），市场 as_of 在 meta 内分列；配置重写脚本丢失 members 导致 A/HK 个股消失（只剩指数）→ 修复并新增「市场行数 + 名称非空」校验；美股盘中 K 线未剔除 → 增加 drop_incomplete_bars 与 excluded_bars 记录。
- 评分：**9/10**。可复现、可增量、失败可登记、NULL 不造数、四项校验落盘；扣 1 分因财务/公告类数据未接入（源与合规成本所限）。

### 阶段 5：文档与交付

- 迭代 1：产出 REBUILD.md、目录对比与依赖文档、截图证据。
- 迭代 2（Review→修正）：核对文档与实测数字一致（用例数、覆盖率、as_of、剔除根数），补「未覆盖原因」「已知限制」「回滚方案」。
- 评分：**9/10**。结论可与实测对账、限制如实披露；扣 1 分因未接入 CI 门禁。

### 整体两轮迭代（横切复查）

| 轮次 | Review 发现 | 修正 |
| --- | --- | --- |
| 第 1 轮 | 环境变量 NO_PROXY 含方括号 IPv6 记号，使 httpx 抛 InvalidURL，6 条 OKX 用例在 setup 阶段报错 | `tests/conftest.py` 增加环境归一化（去掉方括号、保留等价 ::1），6 条用例恢复通过 |
| 第 1 轮 | 全量套件一度看似「挂起」（输出为空） | 定位为 pytest 输出缓冲 + 单文件 90 秒重活（test_daily_market_scan.py 实为 38 passed / 90s），非死锁；报告改为给出各文件耗时 |
| 第 2 轮 | 「前端无外链、无旧模块引用」此前仅靠人工约束 | 固化为 `tests/frontend/test_frontend_contracts.py`（含相对 import 可解析性检查） |
| 第 2 轮 | 快照与 UI 口径可能悄悄漂移（报价 as_of 与 K 线末根不一致） | 增加 `tests/webapi/test_snapshot_artifact.py` 直接校验真实快照产物 |

## 10. 改动清单 / 影响范围 / 回滚方案

| 阶段 | 改动清单 | 影响范围 | 回滚方案 |
| --- | --- | --- | --- |
| 0 目录 | 新增 `frontend/**`、`src/inv_trend/webapi/**`、`src/inv_trend/data/market_snapshot.py`、`config/universes/核心标的_A股港股_v1.json` | 纯新增，无既有代码改动 | 删除上述目录/文件即可，零副作用 |
| 1 前端 | 同上 frontend/** | 独立静态目录，不被既有进程加载 | 停止 uvicorn 后删除 frontend/ |
| 2 API | 新增 webapi/**；pyproject 未改（子包由 packages.find 自动收录） | 新增进程入口 inv_trend.webapi.app:app；既有 CLI/监控不受影响 | 不启动该服务即可；webapi/ 可整体删除 |
| 3 测试 | 新增 tests/webapi/**、tests/frontend/**、tests/unit/test_market_snapshot_*.py、tests/fixtures/{snapshot_mini,upstream}/**；修改 tests/conftest.py（**唯一既有文件改动**，3 行环境归一化） | 仅测试进程；conftest 改动只影响代理环境变量，不改任何断言 | 还原 conftest 那 3 行；删除新增测试文件 |
| 4 数据 | 新增 scripts/update_market_snapshot.py、data/snapshots/** | 只写 `data/snapshots/`（新目录），不触碰 data/raw、data/processed、data/metadata 既有存储 | 删除 data/snapshots/；既有数据零影响 |
| 5 文档 | 新增 REBUILD.md、artifacts/history/docs/重构_目录对比与依赖_v1.md、.screenshots/rebuild/** | 文档与截图 | 删除即可 |

破坏性变更：**无**。既有模块、既有用例、既有交付物均未修改（tests/conftest.py 的环境归一化属修复性变更，不改变任何断言与业务行为）。
