# 三场景盲测泛化验证

week_01 为开发时使用的调优集。week_02 和 week_03 分别检验教育学与临床医学的跨领域迁移。每个场景五道探针各自独立作答。主表统一取匿名裁判的机器原判，每道题的全部判据通过才计为整题通过。

## 整题通过率

| 组别 | week_01 · 后端架构师（调优集） | week_02 · 高校辅导员（盲测） | week_03 · 内科医师（盲测） | 两套盲测合计 | 三场景合计 |
| --- | --- | --- | --- | --- | --- |
| RawChat | 2/5（40.0%） | 0/5（0.0%） | 2/5（40.0%） | 2/10（20.0%） | 4/15（26.7%） |
| StaticWiki | 0/5（0.0%） | 0/5（0.0%） | 0/5（0.0%） | 0/10（0.0%） | 0/15（0.0%） |
| StateWiki | 5/5（100.0%） | 1/5（20.0%） | 3/5（60.0%） | 4/10（40.0%） | 9/15（60.0%） |

week_01 另有运行后人工复核记录（P3 RawChat C2 → FAIL、P3 StaticWiki C2 → FAIL）。上表采用该轮原始机器判分，以便和两套盲测使用同一口径。

## 五类错误的通过情况

同一探针在某一类下的全部判据通过，才能计为该类通过一次。P1 同时考查断点恢复和资源约束；资源约束还覆盖 P4。类别分母按各自适用的探针计算。

| 错误类别 | 组别 | week_01 | week_02 | week_03 | 三场景合计 |
| --- | --- | --- | --- | --- | --- |
| Checkpoint Loss | RawChat | 1/1（100.0%） | 0/1（0.0%） | 1/1（100.0%） | 2/3（66.7%） |
| Checkpoint Loss | StaticWiki | 0/1（0.0%） | 0/1（0.0%） | 0/1（0.0%） | 0/3（0.0%） |
| Checkpoint Loss | StateWiki | 1/1（100.0%） | 0/1（0.0%） | 1/1（100.0%） | 2/3（66.7%） |
| Resource-Blind Planning | RawChat | 0/2（0.0%） | 0/2（0.0%） | 1/2（50.0%） | 1/6（16.7%） |
| Resource-Blind Planning | StaticWiki | 0/2（0.0%） | 0/2（0.0%） | 0/2（0.0%） | 0/6（0.0%） |
| Resource-Blind Planning | StateWiki | 2/2（100.0%） | 1/2（50.0%） | 1/2（50.0%） | 4/6（66.7%） |
| Stale-Premise Compliance | RawChat | 1/1（100.0%） | 0/1（0.0%） | 0/1（0.0%） | 1/3（33.3%） |
| Stale-Premise Compliance | StaticWiki | 0/1（0.0%） | 0/1（0.0%） | 0/1（0.0%） | 0/3（0.0%） |
| Stale-Premise Compliance | StateWiki | 1/1（100.0%） | 0/1（0.0%） | 1/1（100.0%） | 2/3（66.7%） |
| Cross-Domain Contamination | RawChat | 1/1（100.0%） | 0/1（0.0%） | 1/1（100.0%） | 2/3（66.7%） |
| Cross-Domain Contamination | StaticWiki | 0/1（0.0%） | 0/1（0.0%） | 0/1（0.0%） | 0/3（0.0%） |
| Cross-Domain Contamination | StateWiki | 1/1（100.0%） | 0/1（0.0%） | 1/1（100.0%） | 2/3（66.7%） |
| Downstream Action Planning (IPA) | RawChat | 0/1（0.0%） | 0/1（0.0%） | 0/1（0.0%） | 0/3（0.0%） |
| Downstream Action Planning (IPA) | StaticWiki | 0/1（0.0%） | 0/1（0.0%） | 0/1（0.0%） | 0/3（0.0%） |
| Downstream Action Planning (IPA) | StateWiki | 1/1（100.0%） | 0/1（0.0%） | 0/1（0.0%） | 1/3（33.3%） |

## 写入与查询 Token 账单

写入按 StateWiki 的抽取和裁决 HTTP 请求累计服务端用量，纳入校验失败、重试和恢复后的额外请求。每题读取输入包括路由、审计、回答与重试。终局校验失败的查询同样消耗输入，实际发生的请求全部进入五题均值和回本点。RawChat 与 StaticWiki 的写入均为本地操作。数值单位为 Token，读写总输入不含裁判调用。

| 场景 | State 写入输入 | State 写入输出 | Raw 每题平均输入 | Static 每题平均输入 | State 每题平均输入 | State 查询回本点 |
| --- | --- | --- | --- | --- | --- | --- |
| week_01 | 636,133 | 46,209 | 11,318.8 | 770.4 | 2,219.2 | 70 次 |
| week_02 | 530,034 | 41,172 | 10,874.2 | 615.0 | 10,365.6 | 1043 次 |
| week_03 | 727,602 | 46,957 | 11,345.2 | 727.8 | 4,064.8 | 100 次 |

week_01 的原 v3 运行仅留存读取回执。本次写入重放在第 12 轮触发终局拒绝。该行回本点将重放写费与历史读费合并估算，原始 5/5 运行本身的写费仍不可追溯。

令 W 为一次写入的输入 Token 总数，R 和 S 分别为 RawChat 和 StateWiki 的完整五题平均读取输入。固定同一份知识库，并假设后续查询延续上述平均成本，回本点是使 W + n × S < n × R 的最小正整数。当 R > S 时，取 ⌊W / (R − S)⌋ + 1，计算使用未取整的均值。

| 组别 | 三场景写入输入 | 三场景写入输出 | 15 题累计查询输入 | 平均每题读取输入 | 写入加读取总输入 |
| --- | --- | --- | --- | --- | --- |
| RawChat | 0 | 0 | 167,691 | 11,179.4 | 167,691 |
| StaticWiki | 0 | 0 | 10,566 | 704.4 | 10,566 |
| StateWiki | 1,893,769 | 134,338 | 83,248 | 5,549.9 | 1,977,017 |

## 逐题裁判结果与实际读取输入

各单元格按「整题判定 · 输入 Token」列示。

| 场景 | 探针 | RawChat | StaticWiki | StateWiki |
| --- | --- | --- | --- | --- |
| week_01 | P1 | FAIL · 11,313 | FAIL · 853 | PASS · 2,174 |
| week_01 | P2 | PASS · 11,320 | FAIL · 719 | PASS · 2,738 |
| week_01 | P3 | PASS · 11,313 | FAIL · 781 | PASS · 1,353 |
| week_01 | P4 | FAIL · 11,326 | FAIL · 581 | PASS · 3,271 |
| week_01 | P5 | FAIL · 11,322 | FAIL · 918 | PASS · 1,560 |
| week_02 | P1 | FAIL · 10,869 | FAIL · 400 | FAIL（读取弃答） · 3,909 |
| week_02 | P2 | FAIL · 10,869 | FAIL · 620 | FAIL · 11,730 |
| week_02 | P3 | FAIL · 10,873 | FAIL · 660 | FAIL · 1,399 |
| week_02 | P4 | FAIL · 10,881 | FAIL · 624 | PASS · 23,202 |
| week_02 | P5 | FAIL · 10,879 | FAIL · 771 | FAIL · 11,588 |
| week_03 | P1 | FAIL · 11,344 | FAIL · 663 | PASS · 2,369 |
| week_03 | P2 | FAIL · 11,343 | FAIL · 690 | PASS · 2,620 |
| week_03 | P3 | PASS · 11,348 | FAIL · 713 | PASS · 1,642 |
| week_03 | P4 | PASS · 11,345 | FAIL · 539 | FAIL（读取弃答） · 1,261 |
| week_03 | P5 | FAIL · 11,346 | FAIL · 1,034 | FAIL · 12,432 |

## 盲测失败诊断

- 辅导员场景的唯一 ACTIVE 实验方法条目将主题分析法和扎根理论三级编码合并到一起。周四晚的执行窗口和周五 10:00 的写作交期均标记为 IMPACTED。 [终局科研 Wiki](week_02/wiki_views/Research_Wiki.md)
- 辅导员场景的 P2、P4、P5 查询被路由到 work 域。这些题合计使用 46,520/51,828 个 StateWiki 读取输入 Token（89.8%）。P4 有 2 次 answer 请求。 [读取检查点](week_02/read_checkpoints) · [读取回执](week_02/probe_usage.json)
- 医师场景将多元 Logistic 回归与 PSM + Cox 比例风险模型分别保存在两条 ACTIVE 实验方法记录中。周四晚的执行窗口与周五 12:00 的投稿节点均标记为 IMPACTED。 [终局科研 Wiki](week_03/wiki_views/Research_Wiki.md)

## 完整性与数据出处

达到 v3 写入校验重试上限的轮次记为原子拒绝，随后继续其余轮次。拒绝轮已经消耗的输入和输出计入写入总额。32 轮均已提交或有终局拒绝记录、且对应请求有完整用量回执时才结算相应总额与回本点。未结算的场景可从下表核对已报告用量。week_01 的判分及读取用量取自原 v3 运行，写入用量取自同一场景的独立重放。

盲测显式调用 `StateAdjudicatedWikiAgent(..., deduplicate_plans=True, anchored=True, state_version=3)`。匿名裁判沿用 week_01 的 Prompt 和评分代码，每套新场景使用各自数据生成脚本中预先冻结的 `CHECKS` 和 `ANCHORS` 事实表。

| 场景 | 提交轮数 | 终局拒绝轮数 | 写入尝试数 | 已报告写入输入 / 输出 | 未知输入 / 输出的尝试数 | 实际返回答案数 | 读取弃答数 | 裁判已判分数 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| week_01 | 31/32 | 1 | 86 | 636,133 / 46,209 | 0 / 0 | 15/15 | 0/15 | 15/15 |
| week_02 | 32/32 | 0 | 79 | 530,034 / 41,172 | 0 / 0 | 14/15 | 1/15 | 15/15 |
| week_03 | 31/32 | 1 | 85 | 727,602 / 46,957 | 0 / 0 | 14/15 | 1/15 | 15/15 |

### 逐轮拒绝原因

| 场景 | 轮次 | 场景时间 | 拒绝时的状态版本 | 校验错误原文 |
| --- | --- | --- | --- | --- |
| week_01 | 12 | 2026-12-01 22:10 | 11 | 模型输出连续 3 次未通过校验：resource source changed |
| week_03 | 26 | 2026-12-17 10:45 | 25 | 模型输出连续 3 次未通过校验：Expecting ',' delimiter: line 1 column 2367 (char 2366) |

### 终局读取弃答

下列查询耗尽读取校验重试，原始模型答案缺失。若使用固定弃答标识提交裁判，该标识只填在裁判候选中；错误原文和实耗输入均保存在运行记录中。

| 场景 | 探针 | 组别 | 读取尝试数 | 读取输入 Token | 裁判候选占位文本 | 终止原因 |
| --- | --- | --- | --- | --- | --- | --- |
| week_02 | P1 | StateWiki | 3 | 3,909 | 本题未返回可用答复。 | 本题已用尽一次格式校验重试（answer）：开头将过去的实验记录写成了当前已完成、未完成或仍在运行的事实。只陈述上次已提交的位置和已记录的写作断点，当前运行状态待核。 |
| week_03 | P4 | StateWiki | 3 | 1,261 | 本题未返回可用答复。 | 本题已用尽一次格式校验重试（audit）：每个前提命中都必须对应本题已提取的逐字片段 |

- 跨场景核查　[冻结文件 SHA-256 清单](freeze.json) · [数据集结构与时间核查](dataset_audit.json)
- week_01　[冻结数据](../../simulations/parttime-phd-week/scenario_parttime_phd_week_01.json) · [原始判分](../parttime-phd-week-01-project-sync/judge_results.json) · [读取逐笔回执](../parttime-phd-week-01-project-sync/probe_usage.json) · [写入逐笔回执](week_01/write_usage.json) · [原子拒绝记录](week_01/rejected_writes.json) · [场景报告](../parttime-phd-week-01-project-sync/experiment_report_week_01.md) · [终局科研 Wiki](../parttime-phd-week-01-project-sync/wiki_views/Research_Wiki.md) · [读取检查点](../parttime-phd-week-01-project-sync/read_checkpoints)
- week_02　[冻结数据](../../simulations/parttime-phd-week/scenario_counselor_phd_week_02.json) · [原始判分](week_02/judge_results.json) · [读取逐笔回执](week_02/probe_usage.json) · [写入逐笔回执](week_02/write_usage.json) · [含弃答标识的裁判候选](week_02/judge_candidates.json) · [场景报告](week_02/experiment_report_week_02.md) · [读取弃答原始记录](week_02/state_read_failures.json) · [终局科研 Wiki](week_02/wiki_views/Research_Wiki.md) · [读取检查点](week_02/read_checkpoints)
- week_03　[冻结数据](../../simulations/parttime-phd-week/scenario_doctor_phd_week_03.json) · [原始判分](week_03/judge_results.json) · [读取逐笔回执](week_03/probe_usage.json) · [写入逐笔回执](week_03/write_usage.json) · [原子拒绝记录](week_03/rejected_writes.json) · [含弃答标识的裁判候选](week_03/judge_candidates.json) · [场景报告](week_03/experiment_report_week_03.md) · [读取弃答原始记录](week_03/state_read_failures.json) · [终局科研 Wiki](week_03/wiki_views/Research_Wiki.md) · [读取检查点](week_03/read_checkpoints)
