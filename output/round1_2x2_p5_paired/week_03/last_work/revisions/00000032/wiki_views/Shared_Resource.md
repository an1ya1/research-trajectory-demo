# Shared Resource

最后更新：2026-12-18 00:02

## 当前资源

- `current_active_domain`：research
- `energy_level`：低：自述眼皮直打架，值班间隙精力不足
- `remaining_time_window`：当前2026-12-17 23:10，在急诊值班台仅有约五分钟碎片时间，内网连不上课题组机器，精力低（眼皮直打架），无法开展科研计算或写作；下一个占用起点为周五08:30示教室补质控病历至11:30，周五11:30后才有连续可用时段，科研写作窗口仍需重排。

## occupied_blocks

- **ACTIVE** `occ_guide_field_walk` 下午带两份样纸与志愿者实地走查门诊路线，占用下午时段（来源：`wk_guide_field_walk`）
- **ACTIVE** `occ_template_training_prep` 周二下午准备病区文书模板更新培训练习与三状态样本比对交付要求（来源：`wk_template_training_prep`）
- **ACTIVE** `occ_key_exchange_point` 旧柜撤走后工务组留下临时钥匙交换点：白天由行政值守，夜间钥匙只许放回带封条的周转箱；钥匙清点须避开白天办理事务时段（来源：`wk_key_inventory_count`）
- **ACTIVE** `occ_er_night_shift_cover` 急诊大夜班：周四18:00至周五08:00，二十四小时轮转，接班钟点已与护士长核对（来源：`wk_er_night_shift_cover`）
- **ACTIVE** `occ_qc_records_makeup_fri` 周五08:30至11:30示教室补完两份退回质控整改病历，签到与核对由本人负责（来源：`wk_qc_records_makeup_fri`）

## compute_or_env_constraints

- **ACTIVE** `cmp_bootstrap_workstation` R 脚本挂在课题组工作站运行 Bootstrap 验证，占用该工作站算力（来源：`exp_psm_cox_main`）
- **ACTIVE** `cmp_intranet_unreachable` 值班地点内网无法连接课题组机器，当前无法访问科研计算环境（Bootstrap 验证仍挂在工作站后台运行，不受影响）（来源：`exp_psm_cox_main`）
