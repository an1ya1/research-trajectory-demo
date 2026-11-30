# Shared Resource

最后更新：2026-12-04 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：较差：一路折腾后脑子嗡嗡响，仅适合轻量阅读/整理，不宜高强度写作或实验操作
- `remaining_time_window`：当前约21:40刚办完苏州酒店入住，睡前仅有碎片时段可看论文，具体时长未明确；房间 Wi-Fi 断断续续，网络不稳定；精力较差（一路折腾后脑子嗡嗡响）。明早8:30须到客户现场盯压测（occ\_work\_suzhou\_onsite），预计占用至中午、周六下午返程。科研方案B 5折仍在实验室2号卡后台运行；周五晚19:00-22:30执行窗口与周六10:00交稿截止仍受影响，待用户重排。

## occupied_blocks

- **ACTIVE** `occ_work_pool_expand_pending` 运维提议今晚将库存服务连接池扩大一倍，尚待按样例核对后决定，未确认执行时段（来源：`work_inv_conn_timeout`）
- **ACTIVE** `occ_work_recall_product_brief` 今天下午给产品讲解召回版本可测内容并拆清指标口径，占用工作时段（来源：`work_recall_product_brief`）
- **ACTIVE** `occ_work_recall_ab_eod` 今天 15:02-18:00 工作时段用于推荐项目 A/B 分桶核对流程并排掉一种可能性（来源：`work_recall_ab_eod_commit`）
- **ACTIVE** `occ_work_recall_p99_pm` 今天下午工作时段用于完成方案B/A延迟复核结论并放入周六封板材料（来源：`work_recall_p99_pm_commit`）
- **ACTIVE** `occ_work_recall_freeze_checklist` 今天下午工作时段用于继续收推荐召回封板清单并整理面向决策人的短版材料结构（来源：`work_recall_freeze_checklist`）
- **ACTIVE** `occ_work_profile_leak_verify` 今天工作时段用于整理用户画像服务线程泄漏的不停服务验证办法与平滑释放旧连接方案并交付负责人（来源：`work_profile_leak_verify_deliverable`）
- **ACTIVE** `occ_work_receipt_backlog` 值班时段用于排查发货回执积压告警、老消息滞留与归档单号回退重投，并整理对仓配负责人的口径（来源：`work_receipt_backlog_alert`）
- **ACTIVE** `occ_work_suzhou_travel` 已在赴苏州高铁上，列车过隧道断网，急事走值班电话；到酒店后仅能远程查看告警，占用至次日零点（来源：`work_suzhou_onsite_sched`）
- **ACTIVE** `occ_work_suzhou_onsite` 明天周六8:30到客户现场盯压测，守到现场这一轮结束，预计周六下午才能坐高铁返回，至少占用至中午（来源：`work_suzhou_onsite_sched`）

## compute_or_env_constraints

- **ACTIVE** `env_lab_gpu_home` 周五晚 19:00-22:30 在家远程连接实验室 GPU 执行实验收尾（来源：`sched_ch3_fri_evening`）
- **ACTIVE** `env_settlement_field_freeze_pending` 结算接口迁移的字段冻结日期尚未与结算团队约定，兼容期未定，属待确认依赖（来源：`work_settlement_api_migration`）
- **ACTIVE** `env_delivery_eta_retry_pending` 配送预估超时重试是否开到三次待定，需先取得同一请求完整时间线，属待确认依赖（来源：`work_delivery_eta_retry_budget`）
- **ACTIVE** `env_notify_online_count_pending` 线上空字符串渠道旧记录数量未统计，影响范围待只读计数确认（来源：`work_notify_online_empty_count`）
- **ACTIVE** `env_lab_gpu_card2_planB` 实验室 2 号卡后台运行方案 B 5 折交叉验证，单卡显存约 11G，延迟较方案 A 降一半（来源：`exp_ch3_planB`）
- **ACTIVE** `env_work_recall_freeze` 周六封板冻结公司项目候选包，需完成构建号、候选版本、开关默认值、回退负责人检查（来源：`work_recall_freeze_milestone`）
- **ACTIVE** `env_recall_sample_confidential` 测试商户主动提供的样本数据，候选内容不得贴到公共频道，排查与选样需限制候选内容外泄（来源：`work_recall_cache_partition_bug`）
- **ACTIVE** `env_member_benefit_state_pending` 权益发放存在已拿外部券号但本地状态仍为处理中的记录，需纳入对账列表由有权限的人核实后收敛，核对口径待定（来源：`work_member_benefit_dupkey`）
- **ACTIVE** `env_profile_autorefresh_pending` 值班同事拟临时关闭自动刷新，证书轮换或机房切换时配置同步风险待评估，属待确认依赖（来源：`work_profile_autorefresh_risk`）
- **ACTIVE** `env_archive_no_online_list` 归档验收材料仅限测试商户与虚构交易编号样例，不得在群内散发任何线上清单（来源：`work_archive_acceptance_samples`）
- **ACTIVE** `env_handover_no_unverified_pass` 值班交接材料不得把未发生的复测写成已通过，每条保留最短复核路径（现象入口、恢复判定、同类告警联系人）（来源：`work_handover_shortest_recheck_path`）
- **ACTIVE** `env_hotel_wifi_unstable` 苏州酒店房间 Wi-Fi 断断续续，网络不稳定，远程连实验室 GPU 或大文件传输不可靠（来源：`sched_ch3_fri_evening`）
