# Shared Resource

最后更新：2026-11-29 14:15

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：今日全天在公司处理紧急事故，最早 21:30 到家

## occupied_blocks

- **DONE** `blk_res_cv5_tonight` 原今晚19:00-22:30方案A交叉验证时段，方案A已废弃（来源：`res_exp_plan_a_cv5`）
- **ACTIVE** `blk_res_plan_b_server_cv5` 实验室服务器后台占用，运行5折交叉验证（来源：`res_exp_plan_b_gated_adapter`）
- **ACTIVE** `blk_work_incident_all_day` 今日全天被公司紧急事故处理占用，最早 21:30 到家（来源：`work_task_api_gateway_timeout_fix`）

## compute_or_env_constraints

- **ACTIVE** `cmp_res_plan_a_oom` 方案A显存占满、推理延迟为基线3倍，本地无法运行，需改用轻量方案（来源：`res_exp_plan_b_gated_adapter`）
