# zl 折价模块规格

**Created**: 2026-12-15
**Last Updated**: 2026-12-15
**Status**: active
**移植源**: QuantHub `strategies/zl_bs_tv_discount` + `factors/zl_theo_value`（月频终版，回测 ALL 21.34%/期末 51 万）

## 1. 范围与定位

zl 折价 = 全市场存续可转债实时面板 + Top10 月频调仓信号 + 监控事件。
与现有"理论折价"（cbArb 纯债+BS 期权参考值）**并行独立**，理论价为 GBM 蒙特卡洛（ZL 2025 论文口径）。
输出形态对齐现有折价策略（买入/卖出/监控）：持仓建议、调入/调出信号、监控事件。

## 2. 数据流

```
上游（新浪转债行情/东财转债资料+条款/集思录强赎/本地正股历史库）
  → data_fetch/zl_discount（fetch+normalize+MC 指标，Bus 记录）
  → strategy/zl_discount（排名/调仓/门槛/事件，业务判断）
  → ui /api/market/zl-discount（网页面板）+ notification/zl_discount（企业微信推送）
```

## 3. 数据源与更新节奏

| 数据 | 源 | 节奏 |
|---|---|---|
| 转债/正股实时价、成交额 | 新浪转债行情（akshare bond_zh_hs_cov_spot）+ 东财转债资料（bond_zh_cov） | 60s 刷新 |
| 条款（转股价/到期日/到期赎回价/强赎回售条款/评级/公告日） | 东财 datacenter RPT_BOND_CB_LIST | 60s 刷新（低频变化） |
| 强赎事件（最后交易日/最后转股日/强赎价/状态） | 集思录强赎列表 redeem_list（无 cookie 公共 JSON） | 60s 刷新 |
| 正股 250 日历史（σ） | 共享库 `shared/db/stock_price_history_db.py`（已有的直接用）+ 缺券 akshare hfq 增量补（自动更新） | 每轮增量 |
| 交易日历 | akshare tool_trade_date_hist_sina（运行态缓存） | 每日首跑 |

## 4. 理论价（MC）口径

移植 QuantHub `zl_mc_paper`（GBM + literal 赎回状态机 + 回售下修二分 + 现金流贴现）：

- `S_{t+dt}=S·exp((r−σ²/2)dt+σ√dt·Z)`；σ=250 日 hfq 对数收益年化（有效样本<120 不估值）；r=r_rf=0.025（漂移与贴现同率）
- 赎回：滑动 call_window 日内 hit≥call_days → 终止，payoff=max(S·100/X, call_px)
- 回售：连续 put_n_days 日 S≤X·put_trigger 且回售价>BS 近似 → 二分 60 次反算下修转股价，每计息年度最多一次
- 到期：payoff=max(S_T·100/X, V_mat)；票息按终止日前实际发生额贴现
- 种子：`md5(code|date|paper|seed)` 逐券确定性；`n_paths=500`（监控简化，QuantHub 因子层 2000）
- 到期富余：剩余交易日 <25 不估值、不可买（QuantHub min_remaining_days=25）

**与 QuantHub 终版差异（透明标注）**：
1. 票息：东财无逐年票息表，用 COUPON_IR 恒定年率近似（付息日=到期日周年回推）；理论价逐券可偏 ±1~3 元，评分排名高度一致
2. 条款参数：从强赎/回售条款文本解析（连续交易日数/触发比例）；解析失败用标准条款（触发比=REDEEM_TRIG_PRICE/TRANSFER_PRICE，30 窗口/15 天）
3. 价格锚：实时快照价（QuantHub 回测为 14:50 锚）
4. n_paths=500（QuantHub 2000）；纯 paper 模式，不跑 pbv 对照

## 5. 评分与排名

- `discount_score = theory_price / price − 1`（理论价/市价−1，任务书口径）
- 全量排名：score 降序，同分按代码；面板每行显示 `rank`
- Top10 = 排名前 10（target_num=10）

## 6. 月频调仓信号（strategy 层）

- **调仓日 = 每月最后交易日**（QuantHub `is_rebalance_day` 源口径；任务书"月初首交易日"表述与源不符，按源实现，回测成绩对应源口径）
- **补格（逐日）**：持仓<10 直接过筛池顺位补足，不受 top3 门槛
- **替换（仅调仓日）**：候选 score 须严格优于当前持仓序列第 3 深折价（top3 门槛）才调入，换出=score 最低者，不达标即停
- **串行格子预算**：`budget_k=max(remaining−reserve_cash,0)/剩余队列长`，一手（10 张）成本>格预算→跳过留痕+备补位（排名 11 起）入同格再试，余量滚入下一只
- **50% 单票帽**（任务书要求，QuantHub 源无此帽，config `max_single_name_ratio: 0.5`）：单票买入额 ≤ 50% 可部署资金
- 虚拟盘状态（持仓/现金）存运行态 `zl_discount_state.json`，出信号后自动落账（监控口径）

## 7. 强赎与到期事件（监控事件）

**退出口径（2026-12-15 用户裁定，覆盖旧"赎回登记日"锚）**：卖出截止=转债停止交易日（最后交易日）。
- **禁买**：最后交易日 −10 自然日 起禁买（`buy_banFrom`）
- **卖出**：最后交易日 −5 交易日 起加急卖出（`sellFrom`，不等调仓窗）
- 锚点来源：强赎券=集思录最后交易日（`_src=jsl_delist_dt`，缺回退最后转股日/公告日）；到期券=到期日（到期前最后交易日同理，`_src=maturity_date`）
- **状态三态区分**（面板"强赎/到期"列）：`强赎（最后交易日 XX）` / `到期（XX）`（剩余交易日<25）/ `正常`
- **到期富余**：剩余交易日 <25 → 监控事件（到期临近，停止交易日提示），禁买
- 强赎进行中/临近到期券从排名池剔除（面板保留展示、可买否=否+原因）

## 8. 可买否（buyable）判定

可买 = 全部满足：有理论价、未禁买（强赎窗外）、剩余交易日≥25、非 ST、非强赎进行中、10 日均转债成交额>20 万元（不足 10 日样本用可用日均值）、转股期已开始。
不满足时 `buyable=false` + `buyableReason` 显式原因码（不伪造）。

## 9. 接口合同

`GET /api/market/zl-discount`（`?force=1` 强制刷新）：

```json
{
  "success": true,
  "data": { "rows": [], "signals": {}, "events": [], "meta": {} },
  "updateTime": "", "source": "sina_cov_spot+eastmoney_cb_list+jsl_redeem", "tradeDate": ""
}
```

- `rows[]`（全市场存续转债，score 降序；响应行只留展示字段，理论价计算明细不外传）：`code/bondName/price/priceSrc/changePercent/stockCode/stockName/stockPrice/stockPriceSrc/convertPrice/convertValue/premiumRate/theoryPrice/theoryStderr/discountScore/rank/sigma/remainingYears/remainingDays/maturityDate/maturityRedeemPrice/rating/forceRedeemStatus/redeemActive/redeemRecordDate/redeemLastTradeDate/buyBanFrom/sellFrom/isSt/buyable/buyableReason/inTarget/heldQty/invalidReason`，另有策略层附加 `exitStatus`（强赎（最后交易日 X）/到期（X）/正常）
- `signals`：`{ isRebalanceDay, nextRebalanceDate, freq, target: [{symbol,bondName,price,qty,budgetYuan,score}], buy: [...], sell: [...], skipped: [], budgetEachYuan, deployCashYuan, reserveCashYuan }`
- `events[]`：`{ type: redeem_buy_ban|redeem_sell|maturity_warning, code, bondName, date, note }`
- `meta`：`{ model: "zl_mc_paper", nPaths, rRf, sourceNotes: [], gapNotes: [] }`

## 10. 展示规则（React，「转债套利」页子标签「zl 折价」）

- **单表合并版**（主控 2026-12-15 定稿）：面板=摘要行+全市场折价排名一张表，信号/退出状态就地标注，风格延续 ConvertibleCardList/SimpleDataTable
- 摘要行：调仓日/下次调仓/现金/风险事件数/数据时间
- 列序（投资者视角）：排名/转债/代码/转债价/涨跌/正股/正股价/转股价/理论价/折价率/信号/退出状态/可买否
- 信号列：★持仓 或 ★Top10 + ↑调入/↓调出；退出状态列：`强赎·末日 XX`（红）/`到期·日期`（黄）/`正常`（灰）
- 折价率带符号两位百分数、价格两位小数、空值 `--`；接口异常显示错误提示（不静默"暂无数据"）

## 11. 推送规则

- 独立推送模块 `notification/zl_discount`（照 cb_arbitrage 形态）：调仓日推送调入/调出/目标持仓；盘中强赎卖出窗/禁买窗触发即时推送
- Markdown 紧凑逐行；超长由统一发送层截断并保留网页入口
- 推送配置：`config.yaml notification.zl_discount`（enabled/trading_days_only/default_times）

## 12. 配置（config/config.yaml）

- `plugins.data_fetch.zl_discount` / `plugins.strategy.zl_discount` 注册
- `data_fetch.plugins.zl_discount`：refresh_interval_ms=60000、n_paths、r_rf、vol_window/min_obs、min_remaining_days
- `strategy.zl_discount`：target_num=10、top_k_replace=3、reserve_cash、lot_size=10、max_single_name_ratio=0.5、virtual_capital、buy_ban_days=10、sell_days=5、min_avg_turnover_wan=20、freq=monthly
- `storage.runtime_files.zl_discount_state`

## 13. 验收规则

1. `python scripts/check_plugin_boundaries.py` 通过
2. python/node 测试绿（评分公式、排名、top3 门槛、强赎窗、到期门、格子预算、50% 帽、Markdown、推送服务）
3. 本地起服：面板全量可见、信号区块正确、推送链路通
4. 抽 3 日信号与 QuantHub 口径对照（评分公式/排名方向/门槛一致）
5. 服务器部署后远程可达、数据在刷

## 14. 运维事故与防爆（2026-12-15）

**事故现象**：服务器（3.6G 内存 + 1.9G swap）ping 通但 SSH 卡在 banner exchange、HTTP 超时；控制台重启后恢复。

**根因（journal 实证）**：
- `alpha-monitor.service` 停止时 journal 报 `Consumed 9min54s CPU, 3.2G memory peak, 1.0G memory swap peak`（机器总内存 3.6G），无 OOM kill（swap 吸收后死锁）；
- 同日 3 条 `Unit process (python3) remains running after unit stopped`：`runPython` 用 `sh -c` 起 python，exec 超时/重启只杀 sh，python 变孤儿继续吃内存；
- 启动预加载 10 个数据集并发（每个 python 实测 180~280MB）+ 日常同步与盘中刷新锁不同 key 可并行；
- pm2 里还挂着一个旧 `alpha-monitor`（`server/app.js` 不存在）崩湰重启，与 systemd 双管理并存；
- journald 归档 2.9G（无上限）。

**已落地修复**：
- `deploy/alpha-monitor.service`（与服务器 `/etc/systemd/system/alpha-monitor.service`）加 `MemoryMax=2G` / `CPUQuota=80%` / `TasksMax=200` / `KillMode=control-group` / `SendSIGKILL=yes` / `TimeoutStopSec=20` / `ExecStopPost=-/usr/bin/pkill -f data_dispatch.py`；服务由 disabled 改为 enabled；
- `data_fetch/zl_discount/fetcher.py` 入口加跨进程 `flock` 单实例锁（已有实例在跑立即返回失败，由调用方回退缓存）；
- pm2 旧实例删除并 `pm2-ubuntu.service` disable；
- journald `SystemMaxUse=500M` + vacuum（2.9G → 377M）；
- 服务器 `shared/db/market_pairs.py` 因 blob 内含 CRLF + `text=auto` 清洗产生永久假 diff，导致 `deploy/sync_server.sh` 每次都 stash（已清 4 个残留 stash，备份 `/tmp/stash_backup_20261215/`），现用 `git update-index --assume-unchanged` 压住；
- 前端 `renderExit` 一律改用后端 `exitStatus`（临近到期→到期，否则强赎），不再前端自算；风险事件数取后端 `events` 长度；更新时间改 `Asia/Shanghai` 显示。

**实测基准**：单次 `python3 data_dispatch.py zl-discount` = 18.9s / 峰值 RSS 254MB；并发两个实例时第二个返回 `已有实例在运行（文件锁）`。

**待观察**：启动预加载 10 数据集并发是内存峰值主因，MemoryMax=2G 下若触顶会杀单个抓取子进程（回退缓存，不影响服务）；若后续仍频繁触顶，建议把预加载改分批（涉及全局调度器，本次未改）。
## 15. 面板扩展（2026-12-15 二次裁定）

**全量口径**：与「可转债」主表一致（已上市 + 未退市/未到期）；另外剔除定向可转债（代码前缀 `1108`（沪市）/`8100`（北交所），配置 `data_fetch.plugins.zl_discount.exclude_code_prefixes`）。

**退出状态（强赎优先）**：
- 有强赎公告（`redeemActive`）→ `强赎（最后交易日 X）`；缺最后交易日时写 `--` 并计入 `meta.missingRedeemLastTrade`；
- 无强赎公告且剩余交易日 < `min_remaining_days` → `到期（到期日）`；
- 其余 `正常`；任何行只要有最后交易日数据就写出来。
- 监控事件同口径：强赎卖出窗/禁买窗优先，到期临近其次。

**新增列**：
| 列 | 字段 | 口径 |
|---|---|---|
| 序号 | 前端行号 | 从 1 连续编号，不再出现 `--` |
| 剩余年限 | `remainingYears` | 按到期日折算（年） |
| 剩余规模 | `remainingSizeYi` | 集思录 `curr_iss_amt`（亿元）；**数据缺口**：未登录接口只返回 30 只，其余留空并登记 `meta.gaps`，不用发行规模冒充 |
| 资产负债率 | `stockDebtRatio` | 正股最新报告期 `TOTAL_LIABILITIES / TOTAL_ASSETS × 100` |
| 现金 | `stockBroadCashYi` | 与「小额刚兑」同口径：广义现金科目合计（MONETARYFUNDS/TRADE_FINASSET/…共 13 项），亿元 |
| 有息负债 | `stockInterestBearingDebtYi` | 与「小额刚兑」同口口径：短借/长借/应付债券/租赁负债等 10 项合计，亿元 |
| 应付职工薪酬 | `stockStaffSalaryPayableYi` | `STAFF_SALARY_PAYABLE`，亿元 |

**财务数据链**：东财 F10（`Index` 取 companyType → `zcfzbDateAjaxNew` 取最新报告期 → `zcfzbAjaxNew` 取单期资产负债表），每只 3 个请求；缓存 `zl_discount_source_cache.json` 的 `financial` 子键，TTL `financial_cache_ttl_s`（默认 24h），每轮最多补 `financial_max_fetch_per_run`（默认 60）只，并发 `financial_workers`（默认 8）；本轮未补齐的只数写入 `meta.gaps`。

**摘要行**：只留风险事件数 + 更新时间；调仓日/下次调仓/现金与面板无关，已剔除。
## 16. 数据补全与强赎定价（2026-12-15 三次裁定）

**剩余规模数据源**：东财行情中心「可转债比价表」`https://16.push2.eastmoney.com/api/qt/clist/get?fs=b:MK0354`（akshare `bond_cov_comparison` 同源），字段 `f38`=剩余张数，×100 元面值→亿元；分页拉全（每页 100），**每轮重拉不缓存**（行情实时），拉不到才回退缓存并登记 `meta.gaps`。

**强赎判定收紧**：只有集思录 `redeem_flag=Y` 才算已公告强赎；仅有最后交易日/登记日（如金诚转债 `flag=N`）属于到期前停止交易，不算强赎。强赎价取集思录 `force_redeem` 文本中的「赎回价 X 元/张」（缺失时用东财 `EXECUTE_PRICE_SH/HS` 兑底，仍缺则登记 `meta.missingRedeemPrice`）。

**强赎券定价（2026-12-16 改口径）**：理论价值 = **max(转股价值, 强赎价)**，不再走 MC；其余券照常 MC 估值。

**面板布局（2026-12-16）**：zl 面板合并为单一终端窗口（与主表一致），口径说明移到网页尾部小字注释。

**强赎券定价**：剩余期限改为**最后交易日**，到期兑付改强赎赎回价，不再走强赎/回售状态机（赎回已确定）；定价期限写入 `valuationEndDate/valuationEndSrc`。

**排序参与**：到期富余门槛（`min_remaining_days`）只管买入，**不再阻断估值**：强赎与即将到期的券照常有理论价并参与排序，仅在信号层（可买否/目标池）剔除。

**可买否分级**：`1 ST` / `2 强赎` / `3 即期` / `4 可买`（其他阻断原因如未到转股期/流动性不足直接写原因），由 strategy 产出 `buyableLevel/buyableLabel`。

**面板列**：序号（唯一序号，已删排名列）+ 评级列；退出状态强赎/到期均写出最后交易日。
## 17. 催权人现金口径与指标（2026-12-15 用户裁定）

**口径链（全部取东财 F10 最新报告期资产负债表，金额亿元）**：
- 总现金 = 货币资金 + 流动/非流动金融资产（**不含应收款项融资**）；
- 偿债现金 = 总现金 − 应付职工薪酬 − **max**(应付账款 − 应收账款, 0)（应收大于应付时不倒减）；
- 有息负债 = 短借 + 应付短期债券 + **一年内到期非流动负债** + 长借 + 应付债券 + 租赁负债 + 长期应付款 + **永续债/优先股**；
- 清偿后现金 = 偿债现金 − 有息负债。

**指标**：
| 名称 | 公式 | 含义 |
|---|---|---|
| 清偿市值比 | 清偿后现金 ÷ 正股总市值 | 股价里有多少清偿后净现金 |
| 转债现金覆盖倍数 | 偿债现金 ÷ 可转债剩余规模 | 每 1 元转债面值对应多少可动用现金 |
| 现金保障综合分位 | (两项名次相加)/2/当日正常上市可转债总数×100% | 越小越靠前；前 30% 红字、后 30% 绿字、中间正常；任一指标缺失则不给分位 |

- 两个指标在面板上均以**百分数**展示（比率 × 100）。
- 正股总市值：腾讯行情第 45 字段（亿元，实时、无限流）；财务为最新报告期，页面与提示均标注。
- 口径变更时财务缓存自动失效（`financial_schema` 版本号），避免新字段全为空。

**剩余规模双源**：东财比价表（实时，优先）→ 集思录 `GET /webapi/cb/redeem/`（免 cookie、全市场 309 只，与抢权配售插件同做法）兜底；行上给 `remainingSizeSrc` 标源。
