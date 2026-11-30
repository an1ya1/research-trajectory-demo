# Shared Resource

最后更新：2026-11-30 10:18

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：当前处于工作域排查库存服务连接超时；今晚连接池扩容仅为待验证提议，未确认执行；科研周五晚 19:00-22:30 远程 GPU 窗口与周六 10:00 交稿截止暂未受本轮工作占用影响

## occupied_blocks

- **ACTIVE** `occ_work_pool_expand_pending` 运维提议今晚将库存服务连接池扩大一倍，尚待按样例核对后决定，未确认执行时段（来源：`work_inv_conn_timeout`）

## compute_or_env_constraints

- **ACTIVE** `env_lab_gpu_home` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sched_ch3_fri_evening`）
- **ACTIVE** `env_settlement_field_freeze_pending` 结算接口迁移的字段冻结日期尚未与结算团队约定，兼容期未定，属待确认依赖（来源：`work_settlement_api_migration`）
