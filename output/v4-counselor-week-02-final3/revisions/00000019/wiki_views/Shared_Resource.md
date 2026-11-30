# Shared Resource

最后更新：2026-12-09 14:10

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：周三上午试发学风问卷后进入数据核对：需区分重复提交、草稿覆盖与演示记录，分别统计样本覆盖率与回答有效率，周五前完成学院汇报材料

## occupied_blocks

- **ACTIVE** `res_orient_notice_tomorrow` 明日需向全班发出到场可用的通知，占用明日通知发送时段（来源：`work_orient_notice_deliverable`）
- **ACTIVE** `res_room_negotiation_pm` 今日下午两边老师均有空，用于自习室时段协商，占用下午协商时段（来源：`work_room_slot_conflict`）
- **ACTIVE** `res_donation_ledger_pm` 今日下午用于班费与代收款分账调整及班级汇总去重核查，占用下午账务处理时段（来源：`work_donation_ledger_fix`）
- **ACTIVE** `res_study_survey_week` 本周临时增加本科生学风调研：问卷口径核对、今日试发两个班后核对重复提交与草稿覆盖、分别统计覆盖率与有效率、周五提交学院汇报材料，占用本周工作时段（来源：`work_study_survey_align`）
- **ACTIVE** `res_study_focus_group_week` 本周学风焦点小组第一场已完成，需进行两栏编码整理并周五提交一页汇报材料，占用本周工作时段（来源：`work_study_focus_group_report_onepager`）
- **ACTIVE** `res_club_photo_deadline` 明日中午前需完成社团年度风采项目作品提交，占用明日中午前交稿时段（来源：`work_club_photo_submit`）

## compute_or_env_constraints

