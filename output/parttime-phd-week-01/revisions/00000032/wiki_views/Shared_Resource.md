# Shared Resource

最后更新：2026-12-04 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：脑子嗡嗡响，精力较差
- `remaining_time_window`：周五晚 19:00-22:30

## occupied_blocks

- **ACTIVE** `work_handover_next_day` 下一位值班同学明日接手排查交接（来源：`work_deliv_sms_handover`）
- **ACTIVE** `work_eta_conclusion_morning` 2026-12-01 09:12-12:00 值班排查并输出配送预估超时结论，占用上午时段（来源：`work_sched_eta_conclusion_1201`）
- **ACTIVE** `work_review_notes_merge` 补齐评审纪要后合代码的工作承诺，占用当前工作时段（来源：`work_sched_review_notes_merge`）
- **ACTIVE** `work_payment_slowquery_1202` 2026-12-02 13:10 起处理支付查询慢SQL排查与评审准备，占用当前工作时段（来源：`work_task_payment_slowquery_1202`）
- **ACTIVE** `work_ab_check_flow_1202` 2026-12-02 15:02-18:00 处理推荐项目A/B实验分桶核对流程，占用今日下班前工作时段（来源：`work_sched_ab_check_flow_1202`）
- **ACTIVE** `res_review_conclusion_1203` 2026-12-03 12:00-18:00 整理复核结论并放入周六封板材料，占用下午时段（来源：`res_sched_review_conclusion_1203`）
- **ACTIVE** `work_suzhou_depart_1204` 2026-12-04 18:30-23:59:59 乘高铁赴苏州驻场排障，占用晚间个人时间（来源：`work_sched_suzhou_depart_1204`）
- **ACTIVE** `work_suzhou_onsite_1205` 2026-12-05 08:30-18:00 在客户现场盯压测，占用周六白天时段（来源：`work_sched_suzhou_onsite_1205`）
- **ACTIVE** `work_train_tunnel_offline_1204` 列车行程中过隧道断网，急事改走值班电话升级路径，群内消息可能延迟已读（来源：`work_sched_suzhou_depart_1204`）

## compute_or_env_constraints

- **ACTIVE** `res_gpu_remote` 在家远程连接实验室 GPU 执行 5 折交叉验证收尾（来源：`res_exp_plan_a`）
- **ACTIVE** `res_gpu_card2_5fold` 实验室 2 号卡后台运行 5 折交叉验证，单卡显存约 11G（来源：`res_exp_plan_b`）
- **ACTIVE** `res_shadow_qps_latency` 回源校验需设并发上限和熔断开关，避免线上QPS翻倍影响正在对比的P99延迟；达到上限记录跳过（来源：`res_exp_cache_partition`）
- **ACTIVE** `res_test_merchant_data_confidential` 测试商户数据为主动提供样本，候选内容不得贴到公共频道，仅保留可重复比较的摘要和数量（来源：`res_exp_cache_partition`）
- **ACTIVE** `res_hotel_wifi_unstable_1204` 酒店房间 Wi-Fi 断断续续，网络不稳定，影响远程查看与在线操作（来源：`res_exp_review_plan_short`）
