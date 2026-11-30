# Shared Resource

最后更新：2026-12-04 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：一路折腾后脑子嗡嗡响，精力较差，仅能支撑睡前轻量工作
- `remaining_time_window`：2026-12-04 21:40 起为酒店睡前碎片时段，房间 Wi-Fi 断断续续、精力较差，仅适合轻量查看论文；次日 8:30 需赴客户现场盯压测，预计占用至周六下午返回，期间无科研可用窗口

## occupied_blocks

- **ACTIVE** `res_recall_ab_eod` 今日 15:02 起至下班前处理推荐项目 A/B 分桶核对流程与排除一种可能性（来源：`sc_recall_ab_today_eod`）
- **ACTIVE** `res_recall_recheck_pm` 今日下午产出召回复核结论供周六封板材料引用，需先统一分母与错误处理口径（来源：`wk_recall_recheck_conclusion`）
- **ACTIVE** `res_profile_leak_today` 今日下午排查用户画像服务线程泄漏并交付验证办法，占用至下班前（来源：`wk_profile_verify_plan`）
- **ACTIVE** `res_receipt_backlog_morning` 2026-12-04 上午值班处理发货回执积压告警、按仓库拆分消费曲线与业务流水、整理对仓配负责人口径（来源：`wk_receipt_backlog_alert`）
- **ACTIVE** `res_suzhou_travel_1204` 今晚18:30乘高铁赴苏州驻场排障，行程占用至次日凌晨（来源：`wk_suzhou_gateway_onsite`）
- **ACTIVE** `res_suzhou_hotel_1204` 今晚到酒店后仅能远程查看告警，无法安排其他事项（来源：`wk_suzhou_gateway_onsite`）
- **ACTIVE** `res_suzhou_onsite_1205` 周六8:30到客户现场盯压测，守到现场这一轮结束，预计周六下午乘高铁返回（来源：`wk_suzhou_gateway_onsite`）

## compute_or_env_constraints

- **ACTIVE** `res_home_gpu` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sc_fri_evening`）
- **ACTIVE** `res_recall_sample_confidential` 召回排查数据为测试商户主动提供的样本，候选内容不得贴到公共频道（来源：`wk_recall_cache_partition`）
- **ACTIVE** `res_archive_sample_confidential` 归档验收仅使用测试商户与虚构交易编号样例，不得在群内散发任何线上清单（来源：`wk_archive_acceptance_samples`）
- **ACTIVE** `res_train_tunnel_offline` 列车过隧道会断网，期间无法通过群消息及时响应，急事需走值班电话升级（来源：`wk_handover_ledger_1204`）
- **ACTIVE** `res_hotel_wifi_unstable` 苏州酒店房间 Wi-Fi 断断续续，网络不稳定，不适合依赖远程 GPU 或大流量操作（来源：`sc_fri_evening`）
