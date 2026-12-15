# 1215-zl-discount-v2 执行记录

1. 数据探查：集思录 `cb_list_new` 无 cookie 只返回 30 只（剩余规模缺口）；东财 F10 资产负债表字段验证（TOTAL_ASSETS/TOTAL_LIABILITIES/STAFF_SALARY_PAYABLE）。
2. 实现：source 新增 jsl 列表 + 财务指标（缓存/限量）；fetcher 剔除定向与未上市；strategy 退出状态强赎优先；UI 新增序号与 6 列、精简摘要行。
3. 服务器：CPUQuota 200%、MemoryMax 2.5G、预加载分批、监控接口 60s 缓存、market_pairs 假 diff 永久修复。
4. 验证：pytest 64 passed；node zl 7 passed；边界检查 zl 零违规；本地实跑 zl-discount 字段非空验证；浏览器实测面板。
5. 三次裁定：剩余规模改用东财行情中心比价表（akshare bond_cov_comparison 同源，实时、全市场）；强赎判定收紧为 redeem_flag=Y；强赎券按最后交易日+强赎价定价；即期/强赎正常参与排序；可买否改 1 ST/2 强赎/3 即期/4 可买；删排名列、加评级列。
6. 催权人口径：总现金/偿债现金/清偿后现金 + 净现金占市值比 + 转债现金覆盖倍数（用户裁定：应收净额地板 0、有息负债含一年内到期+永续债/优先股、总现金不含应收款项融资）；剩余规模加集思录 webapi 免 cookie 兜底源；正股总市值走腾讯；页面标注公式。
