# 1215-zl-discount-v2

任务类型：实现 + 口径变更
目标：zl 折价面板扩展（全量口径/定向剔除/序号/退出状态强赎优先/新增列）+ 服务器加载速度与资源配额。
范围：`data_fetch/zl_discount/*`、`strategy/zl_discount/service.py`、`ui/src/components/ZlDiscountCardList.jsx`、`start_server.js`（预加载分批 + 监控缓存）、`config/config.yaml`、`/etc/systemd/system/alpha-monitor.service`。
约束：不改其他插件；缺数据必须登记缺口，禁止用发行规模冒充剩余规模；财务口径与小额刚兑一致。
影响的正式 spec：`specs/zl-discount.md` §15。
