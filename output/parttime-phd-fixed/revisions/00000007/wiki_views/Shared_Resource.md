# Shared Resource

最后更新：2026-11-29 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：低，脑子快烧干了
- `remaining_time_window`：睡前约 45 分钟（2026-11-29 21:40 起）

## occupied_blocks

- **ACTIVE** `res_block_1129_evening` 科研执行时段 2026-11-29T19:00:00 至 2026-11-29T22:30:00，用于 5 折交叉验证与 3.2 节写作（来源：`res_sched_1129_evening`）
- **ACTIVE** `work_block_1129_pm_deploy` 工作占用：下午测试环境部署窗口（具体起止时刻未给出，待确认）（来源：`work_meeting_qa_deploy`）
- **DONE** `work_block_1129_incident` 工作占用：紧急事故处理，2026-11-29T14:15:00 至 2026-11-29T21:30:00，已结束（来源：`work_task_api_gateway_incident`）

## compute_or_env_constraints

- **ACTIVE** `res_compute_plan_a_oom` 方案 A 显存占满、推理延迟为基线 3 倍，本地无法运行，已改用轻量方案 B 并转服务器后台（来源：`res_exp_plan_a_cv5`）
