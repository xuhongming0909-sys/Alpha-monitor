# 1215-zl-discount-v2 执行记录

1. 数据探查：集思录 `cb_list_new` 无 cookie 只返回 30 只（剩余规模缺口）；东财 F10 资产负债表字段验证（TOTAL_ASSETS/TOTAL_LIABILITIES/STAFF_SALARY_PAYABLE）。
2. 实现：source 新增 jsl 列表 + 财务指标（缓存/限量）；fetcher 剔除定向与未上市；strategy 退出状态强赎优先；UI 新增序号与 6 列、精简摘要行。
3. 服务器：CPUQuota 200%、MemoryMax 2.5G、预加载分批、监控接口 60s 缓存、market_pairs 假 diff 永久修复。
4. 验证：pytest 64 passed；node zl 7 passed；边界检查 zl 零违规；本地实跑 zl-discount 字段非空验证；浏览器实测面板。
