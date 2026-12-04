# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 监测站点、小时雨量、日累计雨量 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 评审项目、评审专家、评审意见 |
| 工程治理 | `engineering_treat` | 治理工程 | 关联隐患点、工程类型、承建单位 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、申请金额 |
| 分期资金看板 | `fund_phase.py`（`engineering_phase`/`fund_voucher`/`bank_receipt`/`fund_check`/`fund_event`） | 治理期次、拨付凭单 FP、银行回执、核验单 CH | 工程编号+期次、核签额度、已到款、在途、可再批准额度 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 分期资金看板（EN-831 场景）

工程治理新增「按治理期次核对到款」的分期资金看板（前端导航 **分期资金看板**，路由 `/fund-phase`），
后端新增领域模块 `engineering_phase`（治理期次核签）、`fund_voucher`（拨付凭单 FP-xxx）、
`bank_receipt`（银行回执）、`fund_check`（额度核验单 CH-xxx）、`fund_event`（额度事件台账），
领域逻辑集中在 `backend/app/services/fund_phase.py`，专用路由在 `backend/app/routers/fund_phase.py`。

### 核对口径（金额单位：万元）

- 严格核对键为 **(工程编号, 期次)**：同名工程 `EN-902`（工程名称同为「云栖河边坡治理工程」）
  与同一工程的 `EN-831 二期` 到款，都不会计入 `EN-831 一期`。
- **已到款**：银行回执状态「已回包」且键匹配的金额合计（现金口径）。
- **已批准未到账（在途）**：状态「已批准」但回执未回包的凭单金额；批准即占用额度。
- **可再批准额度 = 期次核签额度 − 已批准凭单金额合计**（含已到账与在途）；
  新批准后本期有效拨付总额不得越过核签额度，闸门在批准事务内重算。
- **工程尚欠 = 核签额度 − 已到款**。银行回执补报只更新到账/欠款，
  绝不改写凭单冻结的「核签期次 / 凭单金额 / 当时欠款」。
- 领出、送审（未批准）不占额度；批准通过才占用，驳回不占用。

### 种子场景（初始状态）

| 对象 | 编号 | 金额 | 状态 |
| --- | --- | --- | --- |
| 治理期次 | EN-831 / 一期 | 核签 80 | 目标期次 |
| 到款凭单 | FP-406 | 30 | 已到账（回执 BK-20260912-046） |
| 在途凭单 | FP-407 | 20 | 已批准、银行未回包（冻结当时欠款 50） |
| 下一笔凭单 | FP-408 | 申请 25 | 看板已生成、待甲领出 |
| 额度核验单 | CH-779 | 实际可办 30 | 含 FP-407 在途占用说明，FP-408 的 25 可办 |
| 隔离陷阱 | EN-831/二期 FP-701/FP-702 | 到款 40 + 在途 30 | 另一期次 |
| 隔离陷阱 | EN-902/一期 FP-801 | 到款 60 | 同名工程 |

### 主要接口（均前缀 `/api`，动作结果沿用 `{ ok, message, ... }` 约定）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/fund-phase/dashboard` | 看板全量聚合（期次汇总、目标期次、隔离陷阱、CH 核验单、凭单、事件）；别名 `/fund-phase/board`、`/dashboard/fund-phase` |
| GET | `/fund-phase/phases` | 各治理期次核对汇总 |
| GET | `/fund-phase/vouchers`、`/fund-phase/vouchers/{凭单编号}` | 凭单列表/详情（含冻结快照） |
| GET | `/fund-phase/checks/{CH编号}` | 额度核验单（如 `CH-779`） |
| GET | `/fund-phase/events` | 额度占用事件台账 |
| POST | `/fund-phase/generate-next` | 为期次生成下一笔拨付凭单（已有待领出凭单时幂等返回 FP-408） |
| POST | `/fund-phase/vouchers` | 经办人同期提交申请（乙的 15 万 → FP-409） |
| POST | `/fund-phase/vouchers/{no}/claim` | 财务从看板领出（甲领 FP-408） |
| POST | `/fund-phase/vouchers/{no}/submit` | 送审（可带 `amount`） |
| GET/POST | `/fund-phase/vouchers/{no}/precheck` | 批准前核验期次与可再批准额度 |
| POST | `/fund-phase/vouchers/{no}/approve` | 批准闸门；超额返回 `ok:false` 与 `failure`（`primary_cause`、`cause_codes`、`blockers`、缺口） |
| POST | `/fund-phase/vouchers/{no}/receipt`、`/fund-phase/receipts/report` | 补报银行回执（冻结值不变，`frozen_intact` 回传） |
| POST | `/fund_voucher/{id}/actions` | 兼容全站动作约定（`领出凭单/提交送审/批准核验/补报银行回执`） |

超额驳回的结构化原因区分：`OTHER_VOUCHER_OCCUPATION`（其他凭单抢先占用，如乙 FP-409 的 15 万）
与 `BANK_RECEIPT_PENDING`（在途款银行尚未回包，如 FP-407 的 20 万），并逐笔列出占用凭单。

### 任务书时序与核验结论

1. 初始：EN-831 一期核签 80、实到 30、在途 20 → 已批准占用 50、**可再批准 30**、回包前**尚欠 50**；CH-779 说明在途占用下**实际能办 30 万**，FP-408 的 25 万可办。
2. 甲领出 FP-408（25 万）暂不送审：领出不占额度；乙不能重复领。
3. 乙提交 FP-409（15 万）并先获批：占用累计 65、可再批准仅剩 **15**（乙在该时刻占到额度）。
4. 甲送审 FP-408（25 万）并批准：25 > 15，缺口 10，**驳回**；接口说明主因是乙 FP-409 其他凭单占用，同时列明 FP-407 的 20 万银行尚未回包仍占额度。FP-408 需重核（可改报 ≤15 万）。
5. 银行补报 FP-407 的 20 万回执：已到款 30→50，**工程尚欠 50→30**；FP-407/FP-408 冻结的期次、金额、当时欠款（50）均不变；回执回包不释放批准额度。
6. 甲改报 15 万重核获批：本期有效拨付恰好 **80 万封顶**；此后再报 1 万仍被拒。

一键端到端核验（自动起临时库与 uvicorn，52 项断言）：

```bash
cd backend
.venv/bin/python scripts/verify_fund_phase.py
```

前端页面提供同样的分步操作按钮与「一键重演 EN-831 场景」，关键元素带 `data-testid`
（如 `stat-cap/stat-received/stat-pending/stat-available/stat-arrears`、`check-CH-779`、
`claim-FP-408`、`submit-FP-408`、`approve-FP-408`、`create-y-voucher`、`approve-y`、
`receipt-FP-407`、`action-result`、`replay-log`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
