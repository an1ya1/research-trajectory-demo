# Shared Resource

最后更新：2026-12-10 22:30

## 当前资源

- `current_active_domain`：work
- `energy_level`：疲惫（脑子木了），仅能碎片化查看
- `remaining_time_window`：2026-12-10 22:30 已在值班室安顿好家长，手机热点不稳、精力疲惫，仅能碎片化瞄一眼论文，无连续可用写作时段；次日 08:00 起赴本科评估现场迎检，预计占用至 17:00。

## occupied_blocks

- **ACTIVE** `res_orient_notice_tomorrow` 明日需向全班发出到场可用的通知，占用明日通知发送时段（来源：`work_orient_notice_deliverable`）
- **ACTIVE** `res_room_negotiation_pm` 今日下午两边老师均有空，用于自习室时段协商，占用下午协商时段（来源：`work_room_slot_conflict`）
- **ACTIVE** `res_donation_ledger_pm` 今日下午用于班费与代收款分账调整及班级汇总去重核查，占用下午账务处理时段（来源：`work_donation_ledger_fix`）
- **ACTIVE** `res_study_survey_week` 本周临时增加本科生学风调研：问卷口径核对、今日试发两个班后核对重复提交与草稿覆盖、分别统计覆盖率与有效率、周五提交学院汇报材料，占用本周工作时段（来源：`work_study_survey_align`）
- **ACTIVE** `res_study_focus_group_week` 本周学风焦点小组第一场已完成，需进行两栏编码整理并周五提交一页汇报材料，占用本周工作时段（来源：`work_study_focus_group_report_onepager`）
- **ACTIVE** `res_club_photo_deadline` 明日中午前需完成社团年度风采项目作品提交，占用明日中午前交稿时段（来源：`work_club_photo_submit`）
- **ACTIVE** `res_study_coord_meeting` 周三下午学风调研协调会后需处理数据不可比说明、样本覆盖分渠道展示、汇报草稿排版及预约数据解释边界，占用本周工作时段（来源：`work_study_metric_incomparable`）
- **ACTIVE** `res_study_skip_logic` 需用已有导出表拆分满意度分母口径、核对满意度旧/终两列并标注绕开跳转异常，占用本周工作时段（来源：`work_study_skip_logic_denominator`）
- **ACTIVE** `res_study_focus_group2_review` 周四上午复核第二组学生焦点访谈记录并做编码整理，占用工作时段（来源：`work_study_focus_group2_review`）
- **ACTIVE** `res_study_intern_coverage` 周四上午处理实习生归类与覆盖不足说明：整理发放渠道与答卷样本分开的报告说明、确认补发取决于实习单位、拟增公开自愿入口并提醒不重复提交，占用工作时段（来源：`work_study_intern_coverage_note`）
- **ACTIVE** `res_scholarship_review` 周四上午起处理奖学金院赛实践加分复核：设计受理方式、核查备份修订、回应申请人疑问并告知进度反馈渠道，占用本周工作时段（来源：`work_scholarship_review_intake`）
- **ACTIVE** `res_meal_receipt_reconcile` 周四中午起处理团建参访餐费票据逐笔对账：核对总餐单与签收表人数差异、订金与尾款票据关系及垫款分摊口径，占用工作时段（来源：`work_meal_receipt_reconcile`）
- **ACTIVE** `res_study_report_fri_meeting` 周五上午 08:00–12:00 参会汇报学风调研材料，占用工作时段（来源：`work_study_report_fri_window`）
- **ACTIVE** `res_student_crisis_night` 周四 16:00 起赶赴宿舍区处理学生情绪危机并通宵陪护、联络家长交接，至次日零点不可用（来源：`work_student_crisis_night`）
- **ACTIVE** `res_undergrad_eval_onsite` 周五 08:00–17:00 全程参加学校本科评估现场迎检，占用工作时段（来源：`work_undergrad_eval_onsite`）

## compute_or_env_constraints

- **ACTIVE** `res_hotspot_unstable` 值班室手机热点不稳，网络连接受限，无法支撑连续在线写作或大文件同步（来源：`work_student_crisis_night`）
