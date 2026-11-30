# Shared Resource

最后更新：2026-12-01 17:06

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：当前处于工作域排查商户预约配送短信跨日偏差；本轮无明确工作占用时段，科研周五晚 19:00-22:30 远程 GPU 窗口与周六 10:00 交稿截止暂未受本轮工作影响

## occupied_blocks

- **ACTIVE** `occ_work_pool_expand_pending` 运维提议今晚将库存服务连接池扩大一倍，尚待按样例核对后决定，未确认执行时段（来源：`work_inv_conn_timeout`）

## compute_or_env_constraints

- **ACTIVE** `env_lab_gpu_home` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sched_ch3_fri_evening`）
- **ACTIVE** `env_settlement_field_freeze_pending` 结算接口迁移的字段冻结日期尚未与结算团队约定，兼容期未定，属待确认依赖（来源：`work_settlement_api_migration`）
- **ACTIVE** `env_delivery_eta_retry_pending` 配送预估超时重试是否开到三次待定，需先取得同一请求完整时间线，属待确认依赖（来源：`work_delivery_eta_retry_budget`）
- **ACTIVE** `env_notify_online_count_pending` 线上空字符串渠道旧记录数量未统计，影响范围待只读计数确认（来源：`work_notify_online_empty_count`）
