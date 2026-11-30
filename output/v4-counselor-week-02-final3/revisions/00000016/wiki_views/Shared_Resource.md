# Shared Resource

最后更新：2026-12-09 08:35

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：周三上午起用于与老师核对学风调研问卷口径，今日仅试发两个班并记录歧义，周五前完成学院汇报材料

## occupied_blocks

- **ACTIVE** `res_orient_notice_tomorrow` 明日需向全班发出到场可用的通知，占用明日通知发送时段（来源：`work_orient_notice_deliverable`）
- **ACTIVE** `res_room_negotiation_pm` 今日下午两边老师均有空，用于自习室时段协商，占用下午协商时段（来源：`work_room_slot_conflict`）
- **ACTIVE** `res_donation_ledger_pm` 今日下午用于班费与代收款分账调整及班级汇总去重核查，占用下午账务处理时段（来源：`work_donation_ledger_fix`）
- **ACTIVE** `res_study_survey_week` 本周临时增加本科生学风调研：问卷口径核对、今日试发两个班、周五提交学院汇报材料，占用本周工作时段（来源：`work_study_survey_align`）

## compute_or_env_constraints

