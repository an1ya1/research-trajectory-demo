# Shared Resource

最后更新：2026-12-04 18:38

## 当前资源

- `current_active_domain`：work
- `remaining_time_window`：周五18:38已在赴苏州高铁上，列车过隧道会断网，急事走值班电话；到酒店后仅能远程查看告警；周六8:30到客户现场盯压测，预计周六下午返程，期间科研 GPU 收尾与写作窗口不可用

## occupied_blocks

- **ACTIVE** `blk_ch3_fri` 周五晚 19:00-22:30 在家连实验室 GPU 执行实验收尾与 3.2 节写作（来源：`sched_ch3_fri`）
- **ACTIVE** `blk_recall_ab_wed` 周三 15:02-18:00 处理推荐项目 A/B 分桶异常核对流程，今天下班前排掉一种可能性（来源：`work_recall_ab_window`）
- **ACTIVE** `blk_suzhou_train` 今晚18:30乘高铁赴苏州驻场排障，列车途中占用至23:59:59（来源：`work_suzhou_onsite`）
- **ACTIVE** `blk_suzhou_onsite_sat` 周六8:30到客户现场盯压测，守到现场这一轮结束，预计周六下午乘高铁返回（来源：`work_suzhou_onsite`）

## compute_or_env_constraints

- **ACTIVE** `env_ch3_gpu` 在家远程连接实验室 GPU 执行实验（来源：`exp_ch3_planA`）
- **ACTIVE** `env_recall_test_tenant` 测试商户主动提供的样本数据，候选内容不得贴到公共频道（来源：`work_recall_cache_partition`）
