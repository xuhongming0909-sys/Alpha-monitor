# 1215-zl-discount 任务规格

## 任务类型
实现（新插件：zl 折价模块，与现有理论折价并行）

## 目标
在 Alpha monitor 新增 zl 折价模块：全市场存续转债实时面板（转债价/正股价/转股价/理论价/折价率/评分排名/强赎到期状态/可买否）+ Top10 月频调仓信号 + 监控事件 + 企业微信推送 + React 顶层 Tab + 服务器部署验收。策略口径移植自 QuantHub `strategies/zl_bs_tv_discount` + `factors/zl_theo_value`（月频终版，回测 ALL 21.34%）。

## 范围
- 新建：`data_fetch/zl_discount/**`、`strategy/zl_discount/**`、`notification/zl_discount/**`、`notification/styles/zl_discount_markdown.js`、`ui/src/components/ZlDiscountCardList.jsx`、`specs/zl-discount.md`、`tests/test_zl_discount.py`、`tests/zl_discount.test.js`
- 注册点：`config/config.yaml`、`data_dispatch.py`、`start_server.js`（DATASETS+推送）、`ui/routes/market_routes.cjs`、`ui/src/App.jsx`、`ui/src/components/BottomNav.jsx`
- 禁改：现有插件内部（convertible_bond 等只读参照）、`scripts/check_plugin_boundaries.py`、AGENTS.md/CLAUDE.md

## 约束
- 分层铁律：data_fetch 只抓取+标准化+指标计算（照 cb_metrics 形态）；strategy 只算业务；跨插件禁 import；跨层走 The Bus
- 真实数据，缺数显式 null/`--`，禁伪造
- 代码文件 <1000 行，AI-SUMMARY 注释，中文注释
- 内存 ≤8GB，不跑全历史回测

## 口径要点（QuantHub 终版 → 移植）
- 评分=理论价(MC)/市价−1；全量排名；Top10；月频调仓=每月最后交易日（源口径，任务书"月初"与源不符按源）；补格逐日、替换仅调仓日且 top3 门槛
- 强赎登记日−10 自然日禁买 / −5 交易日卖出；登记日=集思录最后转股日，缺回退公告日
- 到期富余 25 交易日内不估值/禁买；50% 单票帽（任务书要求，源无，config 开关）；串行格子预算
- MC=QuantHub zl_mc_paper 内核原样移植（numba literal 赎回+回售下修）；差异：票息恒定年率近似、条款文本解析、实时价锚、n_paths=500

## 对正式规格影响
- 新增 `specs/zl-discount.md`；`specs/spec.md` 模块地图+React 标签数更新（7→8）

## 验收（自信验收，不留待用户）
1. `python scripts/check_plugin_boundaries.py` 通过
2. python/node 测试绿
3. 本地起服浏览器验证：全量 zl 折价面板可见+信号区块正确+推送链路可走
4. 策略输出与 QuantHub 口径抽 3 日对照一致（评分公式/排名/门槛）
5. 部署服务器后远程验收：网站可达、数据在刷
