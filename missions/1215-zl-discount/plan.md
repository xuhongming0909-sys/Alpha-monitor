# 1215-zl-discount 计划与结果

## 步骤
1. [x] 通读规范：AGENTS/CLAUDE/INDEX/spec.md/convertible_bond 插件全套/The Bus/边界检查器
2. [x] QuantHub 口径 digest（Explore 子代理 + 主代理抽查对照源码）
3. [x] specs/zl-discount.md + spec.md 注册（React 标签 7→8）
4. [x] data_fetch/zl_discount：zl_mc.py（移植）+ source.py + metrics.py + normalizer.py + fetcher.py
5. [x] strategy/zl_discount：service.py（排名/调仓/门槛/强赎/到期/预算/50%帽/强赎加急卖）+ service.js
6. [x] config/config.yaml + data_dispatch.py 注册
7. [x] start_server.js DATASETS + notification/zl_discount 推送 + styles
8. [x] ui：market_routes + App.jsx + BottomNav（8 标签）+ ZlDiscountCardList + styles
9. [x] tests：python 26 绿 + node 7 绿 + 全量 pytest 57 绿；边界检查 zl 零违规
10. [x] 本地起服+浏览器验收（信号区块/目标持仓/全市场面板截图核验）+ verify_data_field 三层 PASS
11. [x] 部署服务器 + 远程验收：git push origin main → 服务器 sync_server.sh 拉取（GitHub 443 一度超时后成功）→ pip 依赖校验 → systemctl restart → 本地/公网 /api/health 与 /api/market/zl-discount 双 200、公网 bundle 含 zl 折价页面；sync_remote_env_from_profile.py 链跑通（env 已对齐 no-op）
12. [x] INDEX/MEMORY/mission 收尾 + git commit/push（5e72c3e 主提交 + 部署脚本修复补提交）

## 验证记录
- pytest tests/ 全量 57 passed（含 zl 26 例）
- node --test tests/zl_discount.test.js 7 passed
- python scripts/check_plugin_boundaries.py：zl_discount 零违规（存量 lof_db/lof_iopv 互引 18 条为开工前既有，未触碰）
- python scripts/verify_data_field.py zl-discount rows[0].theoryPrice/discountScore/signals.target[0].symbol 三层 PASS
- 本地起服 node start_server.js：/api/health ok、/api/market/zl-discount 200（304 券全量、Top10 信号、监控事件）；npm run ui:build 通过；tests/smoke_check.js ok
- 存量红（stash 我的改动后复测仍红，确认开工前已红）：convertible_discount 4 例（cb 转债模块内部口径漂移，禁改区）、root_cleanliness（根目录遗留 temp_*.py/holdings*.json 等非本任务文件）


## 遗留
- 存量红（开工前已红，stash 复测确认）：tests/convertible_discount 4 例（cb 转债模块内部口径漂移，禁改区）、tests/root_cleanliness（根目录遗留 temp_*.py/holdings*.json 等非本任务文件）、check_plugin_boundaries 全局 18 条 lof_db↔lof_iopv 互引（zl 零违规）
- deploy/sync_remote_env_from_profile.py 原 ROOT_DIR=parents[2] 起点错误已修（parents[1]）；server_profile.local.yaml 已按链补齐（gitignored）
- 服务器 git stash 留有历史 auto-stash 3 条（market_pairs.py CRLF 噪声，未动）
- 强赎登记日口径：集思录"最后转股日"≈登记日，_src 标注；QuantHub 同款 NOTICE 回退保留

## 风险
- 强赎登记日无直接源：用集思录"最后转股日"≈登记日 + 公告日回退，_src 透明标注
- 票息逐年表缺失：COUPON_IR 恒定年率近似，理论价与 QuantHub 逐券可有 ±1~3 元差异，排名相关性高
- MC 全市场 n_paths=500 单进程约数秒/轮，60s 刷新节奏可承受
