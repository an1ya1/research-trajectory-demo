# Shared Resource

最后更新：2026-12-04 21:40

## 当前资源

- `current_active_domain`：research
- `energy_level`：较差：一路折腾后脑子嗡嗡响，仅适合睡前碎片浏览
- `remaining_time_window`：周五21:40已在苏州酒店办完入住，房间 Wi-Fi 断断续续，精力较差（脑子嗡嗡响），睡前仅有碎片时间可看论文；周六8:30需赴客户现场盯压测，预计周六下午返程，期间无法执行 GPU 实验收尾与写作

## occupied_blocks

- **ACTIVE** `blk_ch3_fri` 周五晚 19:00-22:30 在家连实验室 GPU 执行实验收尾与 3.2 节写作（来源：`sched_ch3_fri`）
- **ACTIVE** `blk_recall_ab_wed` 周三 15:02-18:00 处理推荐项目 A/B 分桶异常核对流程，今天下班前排掉一种可能性（来源：`work_recall_ab_window`）
- **ACTIVE** `blk_suzhou_train` 今晚18:30乘高铁赴苏州驻场排障，列车途中占用至23:59:59（来源：`work_suzhou_onsite`）
- **ACTIVE** `blk_suzhou_onsite_sat` 周六8:30到客户现场盯压测，守到现场这一轮结束，预计周六下午乘高铁返回（来源：`work_suzhou_onsite`）

## compute_or_env_constraints

- **ACTIVE** `env_ch3_gpu` 在家远程连接实验室 GPU 执行实验（来源：`exp_ch3_planA`）
- **ACTIVE** `env_recall_test_tenant` 测试商户主动提供的样本数据，候选内容不得贴到公共频道（来源：`work_recall_cache_partition`）
- **ACTIVE** `env_suzhou_hotel_wifi` 苏州酒店房间 Wi-Fi 断断续续，远程连接实验室 GPU 与在线写作条件不稳定（来源：`sched_ch3_fri`）
