# Persona-Grounded Research Trajectory Graph (MVP Demo) — 开发规格说明书

## 1. 项目定位与核心目标

本项目是一个面向科研构思与演进的交互式 Web 应用（MVP Demo）。它融合了以下三层设计，用于验证**“科研轨迹是问题空间与研究者客观条件约束共同演化的产物”**这一核心假设：

1. **交互层（借鉴 IdeaSynth, CHI '25）**：采用基于节点的画布（React Flow），将核心研究想法拆解为 4 个显式切面（`Problem & RQ`、`Proposed Design & Solution`、`Evaluation Method`、`Contribution & Impact`），提供基于用户文献集的、可操作的改进建议（不打抽象分数），并支持将选定路径编译为研究简报（Research Brief）。
2. **演进层（借鉴 RPG, arXiv 2026）**：底层是有向演进图（Research Progress Graph）。节点带类型（`RQ` / `I` / `IN` / `C` / `L` / `R`），边（Transition）绑定**全局时间索引（`temporal_index`）**和**演进推理（`reasoning`）**。想法更新强制采用**局部化编辑（Localized Edit）**而非整篇重写，并保留**废弃分支（负向记忆）**以防后续重复提出失败路线。
3. **个人约束层（本项目核心创新）**：将研究者的客观处境（算力上限、时间预算、已有代码/数据资产、技能画像）建模为系统一等公民 `ResearcherConstraints`。它实时约束 AI 建议的可行性，作为图谱边演化的显式触发源（`constraint_adaptation`），并支持将超出个人条件的分支标记为 `blocked_by_constraint`（受限暂缓/废弃）。同时严格区分内容来源（`user` / `literature` / `ai_suggestion`）。

---

## 2. 技术栈与目录结构

为确保 MVP 零复杂依赖、开箱即跑，严格采用以下技术栈：

* **后端**：Python 3.10+、`Flask`、`flask-cors`、`openai`（兼容 OpenAI / DeepSeek 等 OpenAI 格式 API，通过环境变量 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL` 配置）。数据持久化使用本地 JSON 文件 `backend/data/workspace.json`。
* **前端**：React 18 + Vite + TypeScript + Tailwind CSS + `reactflow` + `lucide-react`。

### 目标目录结构
```text
research-trajectory-demo/
├── backend/
│   ├── app.py                 # Flask 主入口与所有 REST API
│   ├── llm_service.py         # LLM 调用封装与核心 Prompt 模板
│   ├── seed_data.py           # 内置默认演示数据（首次启动自动生成 workspace.json）
│   ├── requirements.txt
│   └── data/
│       └── workspace.json     # 运行时持久化数据
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx            # 三栏主布局与全局状态管理
        ├── types.ts           # TypeScript 数据结构定义
        ├── api.ts             # 后端 API 请求封装
        └── components/
            ├── LeftPanel.tsx       # 个人客观条件面板（含预设切换）+ 文献托盘
            ├── TrajectoryCanvas.tsx# React Flow 演进画布（自定义节点与带推理的边）
            ├── RightInspector.tsx  # 节点详情编辑、情境化 AI 建议、局部演化操作
            └── BriefModal.tsx      # 研究简报生成与预览弹窗
```

---

## 3. 核心数据模型（JSON Schema）

前后端严格共享以下数据结构：

```json
{
  "next_temporal_index": 5,
  "researcher_constraints": {
    "compute": "单卡 RTX 4090 (24G 显存)，无法全量微调 >7B 模型",
    "time_budget": "3 周（需跑通可复现的 MVP 实验）",
    "existing_assets": [
      "已跑通的音频特征提取 Pipeline (PyTorch)",
      "已清洗的小规模私有标注集 (500 条样本)"
    ],
    "skill_profile": "擅长 PyTorch 工程实验与系统原型，不擅长纯数学理论推导"
  },
  "papers": [
    {
      "id": "L1",
      "title": "论文标题",
      "authors_year": "Author et al., 2025",
      "abstract": "原始摘要文本...",
      "facets": {
        "problem_rq": "论文解决的问题...",
        "method": "核心方法...",
        "evaluation": "评估方式...",
        "limitation": "局限性与未来工作..."
      }
    }
  ],
  "nodes": [
    {
      "id": "I1",
      "type": "I", 
      "status": "active",
      "source_origin": "user",
      "temporal_index": 1,
      "position": { "x": 250, "y": 120 },
      "title": "节点简短标题（<15字）",
      "summary": "用于非 I 节点（RQ/IN/C/L/R）的正文内容",
      "facets": {
        "problem_rq": "仅当 type == 'I' 时使用：问题描述与研究问题",
        "proposed_design": "仅当 type == 'I' 时使用：拟议设计与方法",
        "evaluation_method": "仅当 type == 'I' 时使用：评估方法与实验设计",
        "contribution_impact": "仅当 type == 'I' 时使用：预期贡献与影响"
      },
      "abandon_reason": null
    }
  ],
  "edges": [
    {
      "id": "E1",
      "source_ids": ["I1", "L1"],
      "target_id": "I2",
      "temporal_index": 2,
      "trigger_type": "constraint_adaptation",
      "changed_facet": "proposed_design",
      "reasoning": "由于显存受限（单卡 24G），放弃全量微调，改为复用已有特征管线 + LoRA 轻量适配 @ref[L1]。"
    }
  ]
}
```

### 字段枚举约束
* `node.type`: `"RQ"`（研究问题） | `"I"`（想法更新） | `"IN"`（洞察） | `"C"`（挑战） | `"L"`（文献） | `"R"`（实验结果）
* `node.status`: `"active"` | `"abandoned_epistemic"`（科学/实验证伪放弃） | `"blocked_by_constraint"`（受个人客观条件限制放弃/暂缓）
* `node.source_origin`: `"user"`（用户原创） | `"literature"`（文献事实） | `"ai_suggestion"`（AI 建议生成）
* `edge.trigger_type`: `"evidence"`（文献或实验证据驱动） | `"constraint_adaptation"`（个人条件约束驱动） | `"abandonment"`（废弃分支记录）
* `edge.changed_facet`: `"problem_rq"` | `"proposed_design"` | `"evaluation_method"` | `"contribution_impact"` | `"none"`

---

## 4. 后端 REST API 契约

在 `backend/app.py` 中实现以下接口（若未配置 `OPENAI_API_KEY`，需提供 Mock 回退模式或清晰报错提示，确保前端不崩溃）：

1. `GET /api/workspace`
   * 读取并返回 `workspace.json`。若文件不存在，调用 `seed_data.py` 初始化并保存。
2. `POST /api/workspace/reset`
   * 重置为默认演示数据（方便 Demo 反复演示）。
3. `PUT /api/constraints`
   * 更新 `researcher_constraints` 并持久化。
   * 可选参数 `check_impact: true`：调用轻量检查，返回当前所有 `active` 的 `I` 节点是否与新条件冲突的简要提示列表。
4. `POST /api/papers/ingest`
   * 请求体：`{ "title": "...", "authors_year": "...", "abstract": "..." }`
   * 调用 **Prompt 1** 将摘要解析为 4 个切面，生成新 ID（如 `L2`），同时向 `papers` 数组和 `nodes` 数组（作为 `type: "L"` 节点，可选择是否直接上画布）写入数据。
5. `POST /api/nodes` & `PUT /api/nodes/<node_id>`
   * 支持用户手动创建任意类型节点、拖拽更新 `position`、编辑 `title`/`summary`/`facets`，或手动标记节点为 `abandoned_epistemic` / `blocked_by_constraint`（强制要求填写 `abandon_reason`）。
6. `POST /api/nodes/<node_id>/suggestions`
   * 调用 **Prompt 2**。输入当前节点、全局 `researcher_constraints`、全部 `papers`、以及图中所有已废弃节点（负向记忆）。
   * 返回结构化建议列表，每条建议包含：作用切面、可行性标签（`feasible` / `needs_adaptation` / `blocked`）、具体可操作建议（含 `@ref[L#]` 引用）及约束适配理由。
7. `POST /api/nodes/<node_id>/evolve`
   * 请求体：`{ "target_facet": "proposed_design", "suggestion_text": "...", "user_instruction": "...", "mark_parent_blocked": false }`
   * 调用 **Prompt 3** 执行**局部化编辑（Localized Edit）**：只修改 `target_facet`，其余 3 个切面逐字保留。
   * 在图中创建新 `I` 节点（`source_origin: "ai_suggestion"`，`temporal_index` 自增），创建从 `node_id`（以及被引用的 `L#` 节点）指向新节点的 `Edge`（含 `reasoning`、`trigger_type`、`changed_facet`）。若 `mark_parent_blocked` 为 true，则将原节点或冲突分支标记为 `blocked_by_constraint`。
8. `POST /api/brief/generate`
   * 请求体：`{ "node_ids": ["RQ1", "I1", "I2"] }`
   * 将选定路径的节点整合为一份连贯的一页式 Research Brief（Markdown 或结构化 JSON），附带参考文献列表及当前所遵循的个人约束声明。

---

## 5. 核心 LLM System Prompts（直接写入 `backend/llm_service.py`）

> 所有 Prompt 均强制要求 LLM 输出合法 JSON（启用 `response_format={"type": "json_object"}`），输出语言与用户输入一致（默认中文）。

### Prompt 1：论文切面提取（改造自 IdeaSynth 附录 I.2）
```text
You are a scientific literature parser. Extract structured facets from the provided paper title and abstract.
Respond strictly in valid JSON format matching the user's language (default Chinese):
{
  "problem_rq": "1-2 sentences describing the core problem and research question.",
  "method": "1-2 sentences describing the proposed method or design.",
  "evaluation": "1-2 sentences describing datasets, metrics, or evaluation protocol.",
  "limitation": "1-2 sentences describing limitations, assumptions, or compute/data costs."
}
```

### Prompt 2：个人处境与文献双锚定节点建议（融合 IdeaSynth 附录 I.3 + RPG 负向记忆 + 个人约束）
```text
You are a pragmatic, human-centered research advisor. Your job is NOT to give abstract scores, nor to suggest ideal experiments that ignore reality. You must provide actionable suggestions grounded in BOTH:
1. The user's collected literature (ONLY cite papers from the provided list using @ref[L#] format; NEVER fabricate papers).
2. The researcher's objective constraints (compute, time_budget, existing_assets, skill_profile).
3. Negative memory: NEVER re-propose directions listed in `abandoned_branches`.

Input context:
- Target Idea Node: {node_json}
- Researcher Constraints: {constraints_json}
- Collected Papers: {papers_json}
- Abandoned Branches (DO NOT RE-PROPOSE): {abandoned_nodes_json}

Generate 3 concise, actionable suggestions targeting specific facets of the current idea.
At least ONE suggestion must explicitly diagnose a constraint conflict (if any) and propose a constraint-adapted alternative (e.g., leveraging existing_assets or fitting time_budget/compute).

Respond strictly in valid JSON:
{
  "constraint_diagnosis": "1-2 sentences summarizing how well the current idea fits the researcher's objective constraints.",
  "suggestions": [
    {
      "target_facet": "problem_rq | proposed_design | evaluation_method | contribution_impact",
      "feasibility_status": "feasible | needs_adaptation | blocked_by_constraint",
      "trigger_type": "evidence | constraint_adaptation",
      "suggestion": "1-3 concrete, actionable sentences. Cite papers as @ref[L#].",
      "constraint_rationale": "Explicitly explain why this fits (or adapts to) the user's compute, time, assets, or skills.",
      "referenced_paper_ids": ["L1"]
    }
  ]
}
```

### Prompt 3：局部化演化与转移推理生成（融合 IdeaSynth 附录 I.4 + RPG Localized Edit）
```text
You are executing a LOCALIZED EDIT on a Research Progress Graph (RPG) node.
CRITICAL RULE (RPG Property): You MUST ONLY modify the specified `target_facet`. Copy all other 3 facets VERBATIM from the parent node without rewriting them.

Input context:
- Parent Idea Node: {parent_node_json}
- Target Facet to Edit: {target_facet}
- Adopted Suggestion / User Instruction: {instruction}
- Researcher Constraints: {constraints_json}
- Collected Papers (ONLY cite these): {papers_json}

Respond strictly in valid JSON:
{
  "new_node": {
    "title": "Concise title reflecting the localized update (<15 words)",
    "facets": {
      "problem_rq": "...",
      "proposed_design": "...",
      "evaluation_method": "...",
      "contribution_impact": "..."
    }
  },
  "transition": {
    "trigger_type": "evidence | constraint_adaptation",
    "changed_facet": "{target_facet}",
    "reasoning": "2-3 sentences explicitly stating: (1) which component changed, (2) which literature @ref[L#] or researcher constraint caused it, and (3) why this change makes the project more executable/rigorous.",
    "referenced_paper_ids": ["L1"]
  }
}
```

---

## 6. 前端界面与交互规范（三栏布局）

### 6.1 左栏：个人客观处境面板 + 文献托盘（宽约 320px，可折叠）
* **个人条件约束区（顶部高亮卡片）**：
  * 提供 2 个**一键场景预设按钮**（用于 Demo 现场直观展示对比效果）：
    * 🟢 **“资源充裕模式”**：8xA100 集群 / 6 个月长文周期 / 完整团队。
    * 🟠 **“单卡 3 周极限模式”**：单卡 24G 显存 / 3 周 MVP 周期 / 仅复用现有脚本与 500 条小样本。
  * 下方为 4 个可实时编辑字段：`算力边界`、`时间窗口`、`已有资产（标签列表）`、`技能画像`，附带“保存约束”按钮。
* **文献托盘（底部）**：
  * 展示已添加论文卡片（编号 `L1`, `L2`...，点击可展开查看 4 个切面摘要）。
  * 提供“+ 添加论文”表单（输入标题、作者年份、摘要，提交后调用 `/api/papers/ingest`）。

### 6.2 中栏：科研轨迹画布（React Flow，占满剩余宽度）
* **节点视觉编码**：
  * 按 `type` 区分左边框颜色：`RQ`（红色）、`I`（蓝色）、`IN`（紫色）、`C`（橙色）、`L`（琥珀色）、`R`（绿色）。
  * 每个节点顶部显示两个微标（Badge）：时间编号（如 `#3`）和**来源隔离标签**（`👤 用户` / `📚 文献` / `🤖 AI建议`）。
  * **负向记忆/受限节点样式**：当 `status === "blocked_by_constraint"` 或 `"abandoned_epistemic"` 时，节点变为**半透明灰色 + 虚线边框**，并显示红色/灰色徽章（如 `🚫 受限于条件` / `❌ 已证伪放弃`），悬停或点击可见 `abandon_reason`。
* **有向边视觉编码**：
  * `trigger_type === "constraint_adaptation"`：橙色实线，边标签显示 `⚡ 条件适配 (#t)`。
  * `trigger_type === "evidence"`：蓝绿色实线，边标签显示 `📎 证据驱动 (#t)`。
  * `trigger_type === "abandonment"`：灰色虚线，边标签显示 `🚫 放弃 (#t)`。
  * 点击任意边，在右侧面板或悬浮气泡中展示完整的 `reasoning` 与 `changed_facet`。
* **画布顶部工具栏**：
  * 按钮：`+ 新建节点`、`📄 生成研究简报（基于选中或活跃路径）`、`🔄 重置演示数据`。

### 6.3 右栏：节点详情与局部演化面板（宽约 380px）
当用户点击画布上某个 `I` 节点时展示：
1. **切面编辑器**：可折叠/展开查看并直接编辑 4 个切面文本；若该节点由上游演化而来，**高亮标记本次被局部修改的那个切面（`changed_facet`）**，直观体现 RPG 的局部编辑特性。
2. **个人约束适配建议区**：
   * 按钮：`✨ 获取情境化建议`（调用 `/api/nodes/<id>/suggestions`）。
   * 顶部展示 `constraint_diagnosis` 诊断条。
   * 下方渲染建议卡片：带 `feasibility_status` 颜色标签、引用论文徽章（`@ref[L1]`）、以及 `constraint_rationale`。
   * 每条建议卡片右下角提供按钮：**`⚡ 采纳并局部演化`**（点击后调用 `/api/nodes/<id>/evolve`，自动在画布生成新节点与带 `reasoning` 的边）。
3. **负向记忆操作区**：
   * 提供按钮：`🚫 标记为受限/放弃`，弹出简短输入框填写原因并选择 `blocked_by_constraint` 或 `abandoned_epistemic`。

---

## 7. 内置演示数据（`seed_data.py`）与验收清单

为了启动后即可直观演示核心价值，`seed_data.py` 必须预置一个真实的科研场景（例如：**低资源多模态情感识别** 或 **轻量化大语言模型领域适配**）：
* 预设 2 篇文献（`L1`、`L2`，含完整 4 切面）。
* 预设一条包含 4 个节点的初始演进路径：`RQ1` $\rightarrow$ `I1`（初始高算力全量微调方案） $\rightarrow$ `I1_blocked`（标记为 `blocked_by_constraint`，原因：“单卡 24G OOM，且 3 周内无法完成全量训练”）与 `I2`（通过 `constraint_adaptation` 边局部修改 `proposed_design` 为“冻结主干 + 轻量适配器 + 复用已有特征脚本”）。

### 验收测试流程（Codex 完成后请自检）
1. 启动前后端，画布正确渲染内置演示图谱，能清晰看到**来源标签**、**虚线受限节点**和**带时间索引与推理的边**。
2. 在左栏点击切换 **“资源充裕模式”** 与 **“单卡 3 周极限模式”**，对同一个 `I` 节点分别点击 `获取情境化建议`，验证系统输出的建议与可行性诊断发生明显、合理的差异。
3. 点击某条建议的 **`采纳并局部演化`**，验证画布自动新增 `I` 节点和连接边，且新节点**仅修改了目标切面，其余 3 个切面与父节点完全一致**。
4. 将某个节点标记为放弃后，再次请求建议，验证 AI 不会重复提出已被记录在负向记忆中的方案。