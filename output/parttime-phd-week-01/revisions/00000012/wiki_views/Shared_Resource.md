# Shared Resource

最后更新：2026-12-01 22:10

## 当前资源

- `current_active_domain`：research
- `remaining_time_window`：周五晚 19:00-22:30

## occupied_blocks

- **ACTIVE** `work_handover_next_day` 下一位值班同学明日接手排查交接（来源：`work_deliv_sms_handover`）
- **ACTIVE** `work_eta_conclusion_morning` 2026-12-01 09:12-12:00 值班排查并输出配送预估超时结论，占用上午时段（来源：`work_sched_eta_conclusion_1201`）
- **ACTIVE** `work_review_notes_merge` 补齐评审纪要后合代码的工作承诺，占用当前工作时段（来源：`work_sched_review_notes_merge`）

## compute_or_env_constraints

- **ACTIVE** `res_gpu_remote` 在家远程连接实验室 GPU 执行 5 折交叉验证收尾（来源：`res_exp_plan_a`）
- **ACTIVE** `res_gpu_card2_5fold` 实验室 2 号卡后台运行 5 折交叉验证，单卡显存约 11G（来源：`res_exp_plan_b`）
