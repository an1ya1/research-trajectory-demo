# Shared Resource

最后更新：2026-12-10 22:30

## 当前资源

- `current_active_domain`：work
- `energy_level`：低（自述脑子木了）
- `remaining_time_window`：当前22:30在值班室陪护家长，手机热点不稳、精力低位，仅能碎片化瞄一眼论文，无稳定可用科研时段；下一个占用起点为2026-12-11T08:00:00（本科评估现场迎检至17:00）。

## occupied_blocks

- **ACTIVE** `occ_freshman_room_visit` 工作占用：今日需现场核验教学楼二层无障碍教室的电梯刷卡权限、后门坡道门禁、活动桌可挪动性与入口到座位路线，并据此尽早确认场地以免海报作废。（来源：`work_accessible_route_check`）
- **ACTIVE** `occ_studyroom_negotiation` 工作占用：下午双方老师就自习室撞期进行协商，占用下午时段。（来源：`work_studyroom_meeting`）
- **ACTIVE** `occ_student_crisis_1210` 工作占用：宿舍区学生情绪危机，16:00起赶赴现场通宵陪护、联络家长并等家长抵达后交接，至次日00:00。（来源：`work_student_crisis_night`）
- **ACTIVE** `occ_undergrad_eval_1211` 工作占用：周五8:00至17:00全程参加学校本科评估现场迎检。（来源：`work_undergrad_eval_onsite`）

## compute_or_env_constraints

- **ACTIVE** `env_hotspot_unstable_1210` 网络环境受限：手机热点很不稳，无法支撑稳定在线科研操作。（来源：`work_student_crisis_night`）
