# Shared Resource

最后更新：2026-12-08 22:10

## 当前资源

- `current_active_domain`：research
- `remaining_time_window`：今日下午用于班费与代收款分账调整及汇总去重核查，随后向院里提交组织情况与款项流向说明

## occupied_blocks

- **ACTIVE** `res_orient_notice_tomorrow` 明日需向全班发出到场可用的通知，占用明日通知发送时段（来源：`work_orient_notice_deliverable`）
- **ACTIVE** `res_room_negotiation_pm` 今日下午两边老师均有空，用于自习室时段协商，占用下午协商时段（来源：`work_room_slot_conflict`）
- **ACTIVE** `res_donation_ledger_pm` 今日下午用于班费与代收款分账调整及班级汇总去重核查，占用下午账务处理时段（来源：`work_donation_ledger_fix`）

## compute_or_env_constraints

