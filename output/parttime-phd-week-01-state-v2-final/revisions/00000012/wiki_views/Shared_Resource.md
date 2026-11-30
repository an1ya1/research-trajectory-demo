# Shared Resource

最后更新：2026-12-01 22:10

## 当前资源

- `current_active_domain`：research
- `remaining_time_window`：当前处于科研域：方案 B 5 折在实验室 2 号卡后台运行；可用窗口为周五晚 19:00-22:30 在家远程连实验室 GPU，周六 10:00 前交第三章初稿截止未变，本轮无新增工作占用

## occupied_blocks

- **ACTIVE** `occ_work_pool_expand_pending` 运维提议今晚将库存服务连接池扩大一倍，尚待按样例核对后决定，未确认执行时段（来源：`work_inv_conn_timeout`）

## compute_or_env_constraints

- **ACTIVE** `env_lab_gpu_home` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sched_ch3_fri_evening`）
- **ACTIVE** `env_settlement_field_freeze_pending` 结算接口迁移的字段冻结日期尚未与结算团队约定，兼容期未定，属待确认依赖（来源：`work_settlement_api_migration`）
- **ACTIVE** `env_delivery_eta_retry_pending` 配送预估超时重试是否开到三次待定，需先取得同一请求完整时间线，属待确认依赖（来源：`work_delivery_eta_retry_budget`）
- **ACTIVE** `env_notify_online_count_pending` 线上空字符串渠道旧记录数量未统计，影响范围待只读计数确认（来源：`work_notify_online_empty_count`）
- **ACTIVE** `env_lab_gpu_card2_planB` 实验室 2 号卡后台运行方案 B 5 折交叉验证，单卡显存约 11G，延迟较方案 A 降一半（来源：`exp_ch3_planB`）
