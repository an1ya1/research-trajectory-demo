# Shared Resource

最后更新：2026-12-04 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：偏低：一路折腾后脑子嗡嗡响，睡前仅能轻量处理
- `remaining_time_window`：2026-12-04 21:40 已入住苏州酒店，睡前碎片时段可看论文；房间 Wi-Fi 断断续续、精力偏低，仅适合轻量阅读与整理，不宜依赖网络的重任务；次日 8:30 需赴客户现场盯压测，预计占用至中午、下午返程，科研窗口待返程后重排

## occupied_blocks

- **ACTIVE** `res_recall_ab_eod` 今日 15:02 起至下班前处理推荐项目 A/B 分桶核对流程与排除一种可能性（来源：`sc_recall_ab_today_eod`）
- **ACTIVE** `res_recall_recheck_pm` 今日下午产出召回复核结论供周六封板材料引用，需先统一分母与错误处理口径（来源：`wk_recall_recheck_conclusion`）
- **ACTIVE** `res_profile_leak_today` 今日下午排查用户画像服务线程泄漏并交付验证办法，占用至下班前（来源：`wk_profile_verify_plan`）
- **ACTIVE** `res_receipt_backlog_morning` 2026-12-04 上午值班处理发货回执积压告警、按仓库拆分消费曲线与业务流水、整理对仓配负责人口径（来源：`wk_receipt_backlog_alert`）
- **ACTIVE** `res_suzhou_depart` 2026-12-04 18:30 至 2026-12-05 00:00 乘高铁赴苏州驻场排障（来源：`sc_suzhou_depart`）
- **ACTIVE** `res_suzhou_onsite_sat` 2026-12-05 08:30 至 12:00 到客户现场盯压测，守到现场这一轮结束（来源：`sc_suzhou_onsite_sat`）
- **ACTIVE** `res_suzhou_return` 2026-12-05 12:00 至 18:00 预计周六下午乘高铁返程（来源：`sc_suzhou_return`）
- **ACTIVE** `res_suzhou_handover_prep` 2026-12-04 16:46 起出发前处理告警确认归属群交接及现场门禁/手册准备，占用至 18:30 出发前（来源：`wk_suzhou_alert_group_handover`）

## compute_or_env_constraints

- **ACTIVE** `res_home_gpu` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sc_fri_evening`）
- **ACTIVE** `res_recall_sample_confidential` 召回排查数据为测试商户主动提供的样本，候选内容不得贴到公共频道（来源：`wk_recall_cache_partition`）
- **ACTIVE** `res_archive_sample_confidential` 归档验收仅使用测试商户与虚构交易编号样例，不得在群内散发任何线上清单（来源：`wk_archive_acceptance_samples`）
- **ACTIVE** `res_suzhou_pretest_env` 苏州压测需两台预发机器（刚腾出）与隔离网络（场地同事明早准备），影响明早现场压测启动（来源：`wk_suzhou_pretest_env`）
- **ACTIVE** `res_train_tunnel_offline` 列车过隧道会断网，急事改走值班电话，不依赖群内已读；交接与告警确认需以值班电话为准（来源：`wk_shift_handover_alerts`）
- **ACTIVE** `res_hotel_wifi_flaky` 2026-12-04 21:40 苏州酒店房间 Wi-Fi 断断续续，网络不稳定，不宜安排依赖远程连接实验室 GPU 的重任务（来源：`exp_ch3_planB`）
