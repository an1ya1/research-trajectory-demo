你是本仓库的实现工程师。宪法 = 仓库根 SPEC.md（先完整读一遍）。本任务卡 = M1，只做 M1，做完停下等我下一张卡。\
仓库根：D:\research-trajectory-demo\research-trajectory-demo（嵌套目录，别找错）。\
第一步：把本卡原文存为根目录 TASK_M1.md 并 commit，便于后续会话续作。\
\
【目标】把"个人客观条件"从自由文本 prompt 素材升级为可计算、可审计的一等约束：\
可行性最终裁决交给规则 checker，LLM 只负责资源估算与适配建议，不再自己给自己打分。\
\
【交付物】\
1\. schema v2：researcher_constraints 改 typed 结构——\
&#x20;  compute{vram_gb, gpu_count, max_trainable_params_b(可null), has_cluster}、\
&#x20;  time_budget{weeks}、existing_assets[{id,name,kind:pipeline|dataset|code|model}]、\
&#x20;  skill_profile{tags[], self_report}；保留 notes 自由文本字段兼容旧内容；\
&#x20;  每个约束块带 provenance: user_reported|imported|synthetic（为后续模拟队列预留）。\
2\. backend/constraint_checker.py：纯函数、零 LLM。\
&#x20;  输入 = resource_estimate{required_vram_gb, train_weeks, required_assets[], skill_tags[]} + constraints；\
&#x20;  输出 = verdict(feasible|needs_adaptation|blocked) + violated_rules[{rule, detail}]。\
&#x20;  规则至少含：显存需求 > 可用显存(vram_gb\*gpu_count\*0.9) → blocked；\
&#x20;  train_weeks > weeks → blocked；required_assets 缺失 → needs_adaptation；\
&#x20;  skill_tags 与画像无交集 → needs_adaptation；estimate 缺字段 → needs_adaptation 并标 low_confidence。\
&#x20;  边界相等不算违例。\
3\. llm_service.py：Prompt2/3 强制输出 resource_estimate；建议的最终 feasibility_status\
&#x20;  用 checker 裁决覆盖 LLM 自报标签（LLM 标签仅作 estimate 缺失时回退，标 low_confidence）。\
&#x20;  保留原有铁律：@ref[L#] 只引提供的文献、负向记忆不重提、Prompt3 其余三切面逐字保留。\
4\. 迁移与 API：migrate_v1_to_v2.py（幂等、先备份 workspace.v1.bak）；\
&#x20;  seed_data.py 两个预设改 typed，并给种子 I 节点补 resource_estimate；\
&#x20;  PUT /api/constraints 做 schema 校验（非法类型返回 400）；check_impact 改走 checker。\
5\. 测试：backend/tests/test_constraint_checker.py ≥12 用例（显存/周数边界相等、资产缺失、\
&#x20;  技能不交、estimate 缺字段、null 参数）；test_migration.py（幂等+备份存在）；\
&#x20;  test_api_constraints.py（400/200）；守护测试：evolve 后新节点除 target_facet 外\
&#x20;  三切面与父节点逐字一致。\
6\. 前端最小改动：LeftPanel 渲染 typed 字段；建议卡片 feasibility 徽章改读 checker verdict，\
&#x20;  悬停显示 violated_rules。不许重设计画布与布局。\
\
【禁止】改 SPEC 的科学主张与字段枚举；除 pytest 外新增依赖；把可行性裁决交回 LLM；\
伪造文献；删除 v1 数据；自行开始 M2/M3。\
\
【验收（逐条跑通并贴输出）】\
a. python -m pytest backend/tests -q 全绿；\
b. 起后端，PUT /api/constraints 传 vram_gb="abc" 返回 400、传合法 v2 返回 200；\
c. 同一 I 节点在"资源充裕/单卡3周"两预设下取 suggestions：blocked/needs_adaptation\
&#x20;  判定与 checker 独立计算一致，constraint_rationale 引用具体 violated rule；\
d. 迁移跑两遍结果一致且备份存在；\
e. 提交 CHANGELOG_M1.md：改动文件清单 + 每条设计决策一句理由 + 遗留问题。\
\
【流程】先写失败测试再写实现；每个交付物一个 commit（M1-1…M1-6）；\
与 SPEC 冲突时停下问我，不许改宪法；完成后报告测试摘要+改动清单+遗留问题，然后停止等 M2 卡。\
\
【路线图（只读上下文，不执行）】M2 = 无约束/文本约束/结构化约束三臂评测 harness\
（指标：可行性标注一致率、引用幻觉率、约束违例率）；M3 = 接地 persona 模拟研究者队列\
（带 provenance）+ holdout 真人保真度校验 + 6\~10 人真人用户研究；M4 = workshop 稿。
