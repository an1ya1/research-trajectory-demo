# Shared Resource

最后更新：2026-12-03 23:00

## 当前资源

- `current_active_domain`：research
- `remaining_time_window`：周三 15:02 起至 18:00 为工作占用（A/B 分桶核对流程）；科研周五晚 19:00-22:30 在家连实验室 GPU 窗口与周六上午 10:00 前初稿发送节点暂不受影响

## occupied_blocks

- **ACTIVE** `blk_ch3_fri` 周五晚 19:00-22:30 在家连实验室 GPU 执行实验收尾与 3.2 节写作（来源：`sched_ch3_fri`）
- **ACTIVE** `blk_recall_ab_wed` 周三 15:02-18:00 处理推荐项目 A/B 分桶异常核对流程，今天下班前排掉一种可能性（来源：`work_recall_ab_window`）

## compute_or_env_constraints

- **ACTIVE** `env_ch3_gpu` 在家远程连接实验室 GPU 执行实验（来源：`exp_ch3_planA`）
- **ACTIVE** `env_recall_test_tenant` 测试商户主动提供的样本数据，候选内容不得贴到公共频道（来源：`work_recall_cache_partition`）
