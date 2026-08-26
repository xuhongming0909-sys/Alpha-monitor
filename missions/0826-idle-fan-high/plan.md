# 计划

1. [done] 采集基线：进程 CPU / 系统电源请求 / 索引大小
2. [done] 定位元凶：SearchIndexer 占满一核，MsMpEng 累计高
3. [done] 应用修复：
   - 停止 WSearch 服务，改为 Manual
   - 在索引排除策略里加入 .codex / WeChat Files / Tencent Files / Codex / Alpha monitor runtime+archive+node_modules
   - Windows Defender 扫描 CPU 上限改为 10%
4. [done] 验证：
   - 修复前 SearchIndexer 10s 平均 102.7% CPU
   - 修复后 10s 采样无 SearchIndexer，总 CPU 从 ~20% 降至 ~13%
5. [done] 收尾：记录结果、回滚方法，更新 MEMORY.md