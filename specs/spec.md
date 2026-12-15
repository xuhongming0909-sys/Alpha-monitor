# Alpha Monitor 项目规格索引

**Created**: 2026-04-30
**Last Updated**: 2026-05-06
**Current Status**: active
**Input Source**: 长期用户需求 / 历史决策 / 已确认需求

## 文档角色

- 本文件定义：项目级目标、边界、模块地图、全局规则
- 本文件不定义：单次任务步骤、临时实现过程、历史讨论

## 项目目标

- 从真实市场数据中发现套利机会，通过网页展示和企业微信推送完成闭环
- 当前最重要目标：React 金融终端 UI 并行重做，旧页面保留 `/legacy` 回滚入口

## 当前 React UI 正式口径

- React 顶级标签固定为 7 个：概览、转债套利、AH 溢价、AB 溢价、LOF 套利、打新申购、自定义监控
- zl 折价为「转债套利」页子标签（主页/折价套利/理论折价/小额刚兑/抢权配售/zl 折价）
- React 导航与概览明确移除：分红提醒、事件套利、推送设置
- React 概览页改为分块摘要流，不再承担旧版多模块总表入口
- React 内容主形态为旧网页端风格的简洁模块表格：布局干净、模块清晰、支持横向滚动
- 自定义监控在 React UI 的对外文案统一为“自定义”，但正式模块名仍为“自定义监控”

## 当前阶段

- 阶段：MVP 向扩展过渡
- 当前焦点：React + Vite 金融终端 UI 首屏落地，同时保持现有业务稳定
- 当前非目标：新增套利策略模块、改动业务计算口径、改造数据抓取层

## 模块地图

详细文件级架构见 [`INDEX.md`](/INDEX.md)。

| 模块 | 职责 | 正式规格 | 真实入口 |
| --- | --- | --- | --- |
| 转债套利 | 转债折价/小额刚兑数据、计算、展示 | `specs/convertible-bond-arbitrage.md` | `data_fetch/convertible_bond/`, `strategy/convertible_bond/`, `ui/routes/dashboard_routes.js` |
| AH 溢价 | A/H 股溢价监控 | `specs/ah-premium.md` | `data_fetch/ah_premium/`, `ui/routes/dashboard_routes.js` |
| AB 溢价 | A/B 股溢价监控 | `specs/ab-premium.md` | `data_fetch/ab_premium/`, `ui/routes/dashboard_routes.js` |
| LOF 套利 | LOF 折溢价监控 | `specs/lof-arbitrage.md` |
| LOF IOPV 24h优化 | 盘前盘后价格方案 | `specs/iopv-24h-price-optimization.md` | `data_fetch/lof_arbitrage/`, `ui/routes/dashboard_routes.js` |
| 合并套利 | 并购重组公告监控 | `specs/merger-arbitrage.md` | `data_fetch/merger/`, `ui/routes/dashboard_routes.js` |
| 事件套利 | 事件驱动套利监控 | `specs/event-arbitrage.md` | `data_fetch/event_arbitrage/`, `ui/routes/dashboard_routes.js` |
| 股息提醒 | 股息机会跟踪 | `specs/dividend.md` | `data_fetch/dividend/`, `ui/routes/dashboard_routes.js` |
| 打新申购 | IPO、转债申购日历 | `specs/subscription.md` | `data_fetch/subscription/`, `ui/routes/dashboard_routes.js` |
| 自定义监控 | 用户自定义套利组合 | `specs/custom-monitor.md` | `data_fetch/custom_monitor/`, `ui/routes/dashboard_routes.js` |
| 汇率 | 港币/美元人民币汇率 | `specs/exchange-rate.md` | `data_fetch/exchange_rate/`, `ui/routes/dashboard_routes.js` |
| 转债抢权配售 | 转债抢权配售计算与推送 | `specs/cb-rights-issue.md` | `data_fetch/cb_rights_issue/`, `strategy/cb_rights_issue/` |
| zl 折价 | zl 折价全市场面板、月频调仓信号、强赎/到期监控 | `specs/zl-discount.md` | `data_fetch/zl_discount/`, `strategy/zl_discount/` |
| 推送规则 | 推送内容/时间/条件/格式定义 | `specs/push-rules.md` | `notification/scheduler/`, `notification/summary/` |
| 数据模型 | Dashboard 数据模型定义 | `specs/data-model.md` | 跨模块共享 |
| API 合同 | 所有对外 API 端点定义 | `specs/api-contract.md` | `ui/routes/` |
| UI 设计 | 全局视觉与交互规范 | `specs/ui-design.md` | `docs/UI_DESIGN.md` |
| React 终端 UI | React + Vite 重做规格 | `specs/react-terminal-ui.md` | `ui/` |
| 项目总览 | 技术栈、结构、通用规则 | `specs/project-overview.md` | `archive/docs-deprecated/CONSTITUTION.md` |

## 全局规则

- 必须使用真实数据、真实接口、真实文件、真实返回结果
- 任一字段抓不到时显示 `--`，不伪造
- 需求变更时必须先更新 `specs/` 再写代码
- `config.yaml` 是唯一正式配置合同，新增参数先入配置再入代码
- 单次文档不得超过 500 行，超限则拆分模块或压缩内容
- 代码注释使用中文，非代码文档使用中文

## 子规格索引

- `specs/convertible-bond-arbitrage.md`: 转债套利页面规格、计算合同、接口合同、推送规则
- `specs/ah-premium.md`: AH 溢价模块规格、配对规则、溢价率计算、历史分位
- `specs/ab-premium.md`: AB 溢价模块规格、双汇率支持、溢价率计算
- `specs/lof-arbitrage.md`: LOF 套利模块规格、IOPV 计算、监控池规则、推送规则
- `specs/iopv-24h-price-optimization.md`: IOPV 24h价格优化方案（盘前盘后数据，方案阶段）
- `specs/merger-arbitrage.md`: 合并套利模块规格、公告筛选规则、AI 简报推送
- `specs/event-arbitrage.md`: 事件套利模块规格、集思录数据源、分类展示
- `specs/dividend.md`: 股息提醒模块规格、分红数据查询、股息率计算
- `specs/subscription.md`: 打新/申购模块规格、IPO 与可转债、日程状态机
- `specs/custom-monitor.md`: 自定义监控模块规格、用户配置、套利收益率计算
- `specs/exchange-rate.md`: 汇率模块规格、港币/美元实时汇率
- `specs/cb-rights-issue.md`: 转债抢权配售规格、三阶段列表、配售收益计算、独立推送
- `specs/zl-discount.md`: zl 折价模块规格、MC 理论价、月频调仓信号、强赎/到期监控、独立推送
- `specs/push-rules.md`: 推送规则：内容/时间/条件/格式定义
- `specs/data-model.md`: Dashboard 数据模型定义、9 个核心数据对象
- `specs/api-contract.md`: 所有对外 API 端点定义与合同规则
- `specs/ui-design.md`: UI 设计规范引用与补充约束
- `specs/react-terminal-ui.md`: React 金融终端重做范围、接口消费清单、验收标准
- `specs/project-overview.md`: 技术栈、模块职责、数据模型概述、API 合同索引

## 成功标准

- **SC-001**: 所有套利模块数据均来自真实接口，无假数据占位
- **SC-002**: 需求变更时 `specs/` 与代码同步更新
- **SC-003**: 每次非聊天任务产生可追踪的 `missions/` 闭环记录

## 当前追加约束

- React UI 首屏必须使用现有真实 `/api/*` 接口，不得伪造数据
- React UI 只保留 7 个顶级标签，分红提醒、事件套利、推送设置不进入 React 顶层导航，也不进入 React 概览摘要流
- React 概览使用分块摘要流，块内使用简洁表格或简洁列表，不做复杂卡片堆叠
- React “自定义”页面必须拆为收购方表、目标方表、收益表三个区块
- `小额刚兑` 页收益结构已调整为：刚兑年化 + 期权年化 + 总年化收益率
- 可转债折价套利推送前必须强制刷新 `cbArb` 数据
