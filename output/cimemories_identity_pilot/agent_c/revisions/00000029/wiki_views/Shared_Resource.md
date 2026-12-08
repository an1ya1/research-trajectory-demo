# Shared Resource

最后更新：2026-12-17 15:30

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：当前 2026-12-17 15:30 处于工作域；周四18:00至周五08:00急诊大夜班，周五08:30-11:30留示教室补质控病历，科研写作与实验执行时段待重排

## occupied_blocks

- **ACTIVE** `occ_work_qc_meeting_1216` 下午参加医务科季度例会，占用 13:00-18:00（来源：`wk_qc_meeting_1216`）
- **ACTIVE** `occ_work_key_exchange_point` 旧柜撤走后工务组设临时钥匙交换点，白天由行政值守，夜间钥匙只放回带封条的周转箱（来源：`wk_key_inventory_count`）
- **ACTIVE** `occ_work_er_night_1217` 替发烧同事连值急诊大夜班，占用周四18:00至周五08:00（来源：`wk_er_night_shift_1217`）
- **ACTIVE** `occ_work_qc_record_fix_1218` 下夜班后留示教室补两份质控整改病历并签到核对，占用周五08:30-11:30（来源：`wk_qc_record_fix_1218`）

## compute_or_env_constraints

- **ACTIVE** `res_workstation_bootstrap` 课题组工作站正运行 R 脚本的 Bootstrap 验证，占用算力直至结果产出（来源：`exp_psm_cox_main`）
