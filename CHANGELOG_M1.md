# M1 · 可审计的研究者约束

同一条并行冻结编码器建议估算需要 48 GB、4 周。在资源充裕预设下裁决为 `feasible`，切换到单卡 3 周后，显存和时间两条规则同时将它判为 `blocked`。

## 交付与文件

| 提交 | 文件 | 改动 |
| --- | --- | --- |
| 基线 | `TASK_M1.md` | 指定目录原先没有 Git 历史，首次提交收录任务卡原文与原始工程。 |
| M1-5 | `backend/tests/conftest.py`、`test_constraint_checker.py`、`test_migration.py`、`test_api_constraints.py`、`test_suggestions.py`（均在 `backend/tests/`） | 先提交失败测试，覆盖规则、迁移、HTTP、引用、负向记忆和四个可选演化目标。 |
| M1-1 | `backend/constraint_schema.py` | 定义约束块、资产种类、来源、数值与标签校验，以及资源估算的未知值表示。 |
| M1-2 | `backend/constraint_checker.py` | 纯函数计算最终裁决、逐条违例与低置信标记。 |
| M1-3 | `backend/llm_service.py` | Prompt 2/3、离线模板、影响检查和简报读取 v2；建议返回估算、裁决与规则理由。 |
| M1-4 | `backend/app.py`、`backend/seed_data.py`、`backend/migrate_v1_to_v2.py`、`.gitignore` | 提供两套预设、种子节点估算、迁移与备份、PUT 校验和演化节点估算持久化；运行数据与备份留在本机。 |
| M1-6 | `frontend/src/types.ts`、`frontend/src/components/LeftPanel.tsx`、`frontend/src/components/RightInspector.tsx`、`CHANGELOG_M1.md` | 左栏支持编辑 typed 约束，建议徽章展示裁决，悬停可查规则编号与详情。 |

## 设计决策

- 保留原有 API 字段 `feasibility_status` 的兼容拼写 `blocked_by_constraint`，独立的 `checker.verdict` 使用 `blocked`，以便既有调用方和新徽章都能消费同一次裁决。
- 任何已知硬上限违例都优先判为 `blocked`，同时保留其他违例与低置信标记，避免局部缺失的估算掩盖已知冲突。
- 仅在整项估算缺失且有合法旧标签时启用 `llm_fallback`，此时可从 `feasibility_source` 和 `checker.low_confidence` 追溯标签来源。
- 用资产 ID 匹配依赖，用忽略大小写的标签交集匹配技能；显式空数组表示该项没有需求，缺失或非法值表示估算不足。
- 算力和时间按严格大于比较，显存乘法采用十进制计算，以保留恰好达到上限的合法方案。
- 预设按约束块和资产条目标为 `synthetic`，旧数据标为 `imported`，编辑对应字段后标为 `user_reported`，使界面能够显示来源。
- 两端共享后端预设，资源充裕场景的六个月按 26 周估算，保证快捷按钮与 API 使用同一组数值。
- 迁移先发布原始字节备份，再原子替换工作区；遇到内容不同的已有备份会停止，防止覆盖历史。
- 旧约束全文进入 `notes`，无法解析的算力和周数另记 `unknown_fields`，避免把数字占位当作已知容量。
- 只给切面与种子相同的既有想法补种子估算；用户后续修改切面即清除陈旧估算，防止新方案沿用旧成本。
- 演化时服务器从父节点复制非目标切面，再写入新的总资源估算，使模型误改其余三项也无法进入图谱。

## 验收记录

环境为 Python 3.11 后端虚拟环境，测试工具为 pytest。本机 Windows 沙箱对系统临时目录的原子替换有限制，pytest 临时根目录指向工作区内的 `.pytest_cache`。HTTP 验收使用本机回环 Flask 服务和隔离的工作区。

**a · 失败测试与最终测试**

初次 checker 和迁移测试分别报告模块不存在；建议测试初次为 `8 failed`。在 API 改造前，合法 v2 PUT 返回 400，四个演化切面用例都报告缺少 `resource_estimate`。

```text
python -m pytest backend/tests -q
.................................................                        [100%]
49 passed in 0.90s
```

其中 checker 16 例、API 与局部演化 16 例、迁移 3 例、建议与模型返回值 14 例。

**b · HTTP 校验**

```text
PUT invalid 400 compute.vram_gb 必须是非负有限数值。
PUT rich 200
PUT tight 200
```

非法请求使用字符串 `"abc"`。两次合法请求均验证响应中的约束与提交的完整 v2 对象一致。

**c · 同一节点 I1 的建议**

离线生成后，验收客户端对 HTTP 返回的每个 `resource_estimate` 独立调用 checker，并比对整个审计对象与理由文本。

```text
I1 rich 48 feasible independent_match=True
I1 rich 8 feasible independent_match=True
I1 rich 12 feasible independent_match=True
I1 tight 12 feasible independent_match=True
I1 tight 8 needs_adaptation independent_match=True
跨语料复核需要独立语料。若缺失，先按说话人留出，并注明验证范围。 [missing_assets] 缺少所需资产 ID：cross_corpus
I1 tight 48 blocked independent_match=True
若并行实验超出预算，可先串行试跑单个融合方案。 [vram_limit] 需求 48 GB 超过可用 21.6 GB。 · [time_limit] 训练需要 4 周，预算为 3 周。
evolve 201 verbatim=3/3
```

**d · 真实工作区连续两次迁移**

```text
python backend/migrate_v1_to_v2.py
workspace.json schema_version=2 backup_exists=True
python backend/migrate_v1_to_v2.py
workspace.json schema_version=2 backup_exists=True

v2 SHA-256（两次相同）
CB48A9C1C9C53F25AC8D6D0136E8EA273358051FDFBFD8AD8250F57A577D90AF
workspace.v1.bak SHA-256（与迁移前 workspace.json 相同）
E04E0DDCDC894BDB8EC72A9A2613CDB82CD4412B39A7C74D9F240EE835537E7F
```

**e · 变更记录与前端检查**

本文件随 M1-6 提交。前端使用 v2 数据渲染左栏与徽章，核对规则悬停和低置信回退。构建输出摘录如下。

```text
npm run build
tsc --noEmit && vite build
✓ 1618 modules transformed.
✓ built in 6.52s
```

## 遗留问题

- 种子和离线模板给出规划用量；真实训练时的峰值显存、训练周期与估算之间的偏差仍待实测。
- 本次联调使用离线生成，模型返回异常的路径由替身测试覆盖，尚未验证外部模型服务的端到端生成质量。
- 自定义旧约束中语义不明确的设备、周期或资产类别需由用户补充；原文可在 `notes` 和 `workspace.v1.bak` 中核对。
- 当前估算没有可训练参数量和集群需求字段，`max_trainable_params_b` 与 `has_cluster` 供估算和建议适配参考。
