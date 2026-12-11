# 界记 · 多身份智能体记忆隔离中间件

界记（JieJi）是智能体的记忆中间件：一个用户的多个业务身份各自成域，业务细节互相隔离，时间、精力等资源约束照常跨域穿透。按对话轮次维护两个身份域和共享资源的当前状态。模型从用户原话抽取证据，再提出新增条目、改变状态、补充进展或更新资源的操作。Python 验证整批操作后，一次发布三个 JSON 和对应的 Markdown 视图。读者可以从任意版本追到原话、裁决依据和替代方案。

身份档案可配置（`MEMORY_DOMAIN_PROFILES`）：科研/工作只是默认示例，换成客户经理/合规等任意双身份，内核与接口不变。前端默认打开隔离演示页，并排展示两个身份各自可见的状态、共享层脱敏对照与探针回答对比。

设计借鉴 CUPMem 的领域与槽位基数、写入时失效裁决和查询时前提校验。这里用 `PAUSED` 保存可恢复的任务，用 `IMPACTED` 记录资源变化导致的计划失效。这两个状态是本项目针对科研与工作交替作出的扩展。[STALE，附录 F](https://arxiv.org/html/2605.06527v1#A6)

## 模块结构

- `memory_core/`：记忆核心包，可独立 import，不依赖 Flask 与应用层服务。
  包含状态引擎（`state_engine`）、写入裁决智能体（`agent`）、写入管道（`ingest_turns`）、
  提示词（`prompts`）、写入恢复（`write_recovery`）、交接（`handoffs`）、
  预约指代消解（`appointment_reference`）、排程约束（`planning_constraints`）
  与模型配置（`model_config`）。对外稳定门面在 `memory_core/api.py`：

  ```python
  from memory_core import create_store
  store = create_store("path/to/wiki")          # 版本化 JSON 目录
  snap = store.write(timestamp, user_msg, turn_id="t1")   # 同 turn_id 幂等重试
  answer = store.query(timestamp, question, "research")   # research / work / cross_domain
  store.snapshot(revision=None); store.history()
  ```

  在线模型配置通过 `model_config=` 注入（`api_key` / `base_url` / `model`），
  未注入时回退到 `OPENAI_API_KEY` 等环境变量。核心包依赖清单见
  `memory_core/requirements.txt`（仅在线模式需要 openai，导入与离线流程只用标准库）。
- `backend/wiki_state/`：评测与实验脚本（`eval_*`、`parttime_*`、fixture 等）留在原处；
  其中 8 个核心模块的旧路径保留为兼容别名，全部既有导入与命令不变。
- `backend/wiki_api.py`：HTTP 接口层，改为调用 `memory_core` 门面，
  `/api/wiki` 的路径、字段与错误码保持不变。

## 先跑一天的离线剧本

在项目根目录运行，离线模式只依赖 Python 标准库。

```powershell
python -m backend.wiki_state.eval_day_sim
```

剧本按五个时间片写入。10:30，方案 A 第一折显存溢出，被轻量方案 B 替代。11:30，工作占用下午时段，实验保留恢复点，原表格计划进入待重排。17:15，客户交付完成，切回科研仍需从检查后台指标开始。三次提问分别测试旧时间窗口、任务恢复和继续旧方案的错误前提。

每次运行会在 `simulations/wiki-state-runs/` 下生成独立目录。`comparison.md` 并排展示两组在各时点的回答，`report.json` 保存逐轮状态、操作和场景核查。离线模式使用手写模型回包，可以检验状态迁移和读取边界。模型效果需用在线模式另行测量。

配置下文的模型环境后，运行 `python -m backend.wiki_state.eval_day_sim --live`。全对话基线与状态 Wiki 使用相同的模型、时间和提问。基线在每个提问点看到截至当时的完整对话；Wiki 读取当时已经提交的状态。可用 `--output <空目录>` 指定实验位置。

## 在职博士三组在线对照

同一份 7 轮历史交给完整对话、静态追加 Wiki 和写入时状态裁决 Wiki，分别独立回答 4 道探针。DeepSeek 裁判按原始判据逐项评分，报告并列展示通过数、归因和原始回答。[运行说明与场景文件](simulations/parttime-phd/README.md)

另有一套固定的跨周压力测试，三个 Agent 读取同一份 32 轮对话。静态笔记组额外预置 20 条历史笔记，每题用 BM25 召回 5 条；五道独立探针检验隐式方案替换、跨域撞词、出差造成的计划失效和给导师的交稿安排。[跨周场景与重现命令](simulations/parttime-phd-week/README.md)

## 跑 persona 驱动的记忆条件对照

论文关注一位习惯用 Wiki 记录进展的在职研究者。工作结束、重新打开论文时，个人 agent 能否从上次停下的位置接续，依据当前时间和最新进展给出可执行的建议，同时避开已失效的计划和另一领域的细节？[三天的在职读博人物剧本](backend/wiki_state/persona_fixture.py)

```powershell
python -m backend.wiki_state.eval_day_sim --persona
```

该实验把人物模拟器与被测 agent 分开。事件约束的人物在三天内产生 12 次进展消息和 8 次工作/科研双向切换；隐藏事件账本负责写入已核验的正确 Wiki，使主实验单独检验读取与建议。六个只读探针分别比较完整对话、最近两条消息、同快照生成的普通便签和状态 Wiki。所有条件共用相同的人物消息、查询、模型配置和 Wiki 版本。

`comparison.md` 汇总恢复探针、过期/失效前提探针、跨域污染和 Wiki 接地结果；`report.json` 另存每组实际读取的 `reader_inputs`、回答引用的 `selected_ids` 和输入配对核查。最后还会只修改 Wiki 中的一个恢复点，检查相同提问是否转而使用新下一步。

离线模式的人物和回答均为确定性回包，只验证实验流程、信息隔离与指标计算，不能作为模型效果证据。配置模型后使用 `python -m backend.wiki_state.eval_day_sim --persona --live`；在线自动词组核查需要结合保存的回答进行人工语义复核。

另有一组[辅助机制评测](simulations/paired-recovery/README.md)。其中四个场景由 Codex（LLM）为检查恢复点、计划失效和领域隔离而编写，单独报告[各题的依据可得性](simulations/paired-recovery/prepared-v1/audit.json)和[字面匹配对照](simulations/paired-recovery/prepared-v1/lexical.json)。多模型在线效果待测。

## 如何读状态

已生成的示例包含[三道提问的对照记录](simulations/wiki-state-runs/day-demo/comparison.md)、[切换时的科研 Wiki](simulations/wiki-state-runs/day-demo/revisions/00000003/wiki_views/Research_Wiki.md) 和[该轮裁决操作](simulations/wiki-state-runs/day-demo/revisions/00000003/turn.json)。

| 状态 | 在查询中的用途 |
| --- | --- |
| ACTIVE | 当前可推进的任务或计划 |
| PAUSED | 以停下的位置、下一步和预计用时恢复 |
| STALE | 纠正已放弃或被替换的前提，必要时沿引用找到接续项 |
| IMPACTED | 说明哪个共享时段或资源使承诺失效，等待用户重排 |
| DONE | 完成交付的历史凭据 |

个人 Wiki 默认写入 `backend/data/wiki/`，可通过 `WIKI_STATE_DIR` 指定其他目录。`revisions/<八位版本号>/state_store/` 分别保存 `research_wiki.json`、`work_wiki.json` 和 `shared_resource.json`，同一版本的 `wiki_views/` 保存三个渲染视图，`turn.json` 保存写入记录。版本 0 是空状态。并发写入会检查裁决所依据的版本，重复提交同一轮可按 `turn_id` 重试。

## 本地启动

需要 Python 3.10 或更高版本，以及 Node.js 22 LTS 和 npm。分别在两个 PowerShell 终端进入本项目根目录。

**终端一 · Flask**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**终端二 · Vite**

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

打开 [本地工作台](http://localhost:5173)，默认进入隔离演示页：时间片切换一天的身份变化，双栏并排展示两个身份各自可见的状态条目，共享资源层标注脱敏对照，探针卡片并排比较全对话基线与隔离读取的回答。进入“我的记忆”可查看个人记录，配置模型后可自由输入进展和提问；“状态回放”保留逐轮裁决依据与证据视图。示例在独立临时目录中运行。

Vite 将同源的 `/api` 请求转发到 `127.0.0.1:5000`。macOS 或 Linux 可将以上 Python 路径换为 `.venv/bin/python`，将 `npm.cmd` 换为 `npm`。

| HTTP 入口 | 用途 |
| --- | --- |
| GET /api/wiki | 当前个人快照、最新写入记录和模型可用性 |
| POST /api/wiki/turns | 提交 `timestamp`、`turn_id`、`user_msg`，可选 `assistant_msg` |
| POST /api/wiki/query | 提交 `user_query`，可选 `domain`（research / work / cross_domain）和 `timestamp` |
| GET /api/wiki/demo | 读取隔离的离线示例、各时间片快照和对照回答 |

写入使用 ISO 8601 时间。重试同一轮时复用时间、消息和 ID。查询返回前提判定、命中条目和答复。询问下一步只读取所选领域和共享资源，查询本身不会推进版本。

## 在线模型

调用兼容服务时，在启动后端的同一终端设置以下变量。将占位值替换为服务商实际提供的配置。

```powershell
$env:OPENAI_API_KEY = "<服务商密钥>"
$env:OPENAI_BASE_URL = "<兼容服务的 API 根地址，如 https://api.openai.com/v1>"
$env:OPENAI_MODEL = "<支持 JSON 对象输出的模型 ID>"
.\.venv\Scripts\python.exe app.py
```

默认底座为 `gpt-4o-mini`。从项目根目录运行在线实验时，可用 `.\backend\.venv\Scripts\python.exe -m backend.wiki_state.eval_day_sim --live` 复用后端依赖。

## 记忆服务接口（供外部 Agent 接入）

`/api/memory` 是面向外部客户端（curl、其他 Agent）的服务接口，与演示用的 `/api/wiki` 分开。所有端点要求 `Authorization: Bearer <token>`；token 来自环境变量 `MEMORY_SERVICE_TOKEN`，未配置时拒绝一切请求（fail-closed）。存储目录按 `MEMORY_STATE_DIR` > `WIKI_STATE_DIR` > `backend/data/memory` 取值，默认独立于演示数据。

```powershell
cd backend
$env:MEMORY_SERVICE_TOKEN = "<自定义服务口令>"
$env:OPENAI_API_KEY = "<服务商密钥>"   # 写入/查询需要在线模型
.\.venv\Scripts\python.exe app.py
```

| HTTP 入口 | 用途 |
| --- | --- |
| GET /api/memory/health | 鉴权后返回模式与身份档案，不含状态数据 |
| POST /api/memory/write | 提交 `timestamp`、`turn_id`、`user_msg`，可选 `assistant_msg` |
| POST /api/memory/query | 提交 `user_query`，可选 `domain` 和 `timestamp` |
| GET /api/memory/snapshot | 读取快照与回执，可选 `revision`；只读，无需模型 |

错误码：401 未带或带错 token；409 版本冲突；422 时间/字段校验失败；502 模型调用失败（自动重试一次后仍失败）；503 未配置 token 或未配置模型密钥。

域身份可配置：`MEMORY_DOMAIN_PROFILES` 指向一个 JSON 文件（形如 `{"research": {"role": ..., "project": ..., "anchors": [...]}, "work": {...}}`），即可把两个域解释为任意两种业务身份（如客户经理/合规）。内部域键 `research`/`work` 是存储协议，不随身份改名；身份说明会编译成提示词前缀注入模型调用。

共享层脱敏：写入发布前，`occupied_blocks` 的描述若含来源域条目标题或用户原话长短语，会替换为中性占位「占用时段（业务细节见来源域条目）」；时间窗等资源约束照常跨域穿透；审计原文完整保留在版本回执中。

## MCP server（stdio）

`memory_core/mcp_server.py` 是零第三方依赖的 MCP server，暴露 `memory_write` / `memory_query` / `memory_snapshot` 三个工具，供支持 MCP 的 Agent 客户端直接挂载。在仓库根目录运行：

```powershell
$env:MEMORY_STATE_DIR = "<记忆存储目录>"
$env:OPENAI_API_KEY = "<服务商密钥>"
.\backend\.venv\Scripts\python.exe -m memory_core.mcp_server
```

客户端配置示例（JSON）：

```json
{"mcpServers": {"memory-core": {"command": "<仓库根>/backend/.venv/Scripts/python.exe",
  "args": ["-m", "memory_core.mcp_server"], "cwd": "<仓库根>",
  "env": {"MEMORY_STATE_DIR": "<记忆存储目录>", "OPENAI_API_KEY": "<服务商密钥>"}}}}
```

协议为 JSON-RPC 2.0（initialize / ping / tools/list / tools/call），版本 `2024-11-05`。`memory_snapshot` 只读、无需模型密钥；写入与查询需要在线模型。工具执行失败以 `isError` 结果返回中文错误说明。

## 轨迹示例（科研场景画布）

导航中的“轨迹示例”打开原有的构思画布，读取 `backend/data/workspace.json`。图谱节点描述想法和文献，缺少部分当前状态与原话证据，因此个人 Wiki 从空状态开始。图谱接口、字段和演示数据见 [图谱规格](SPEC.md)。图谱在离线时支持原有的模板生成，以下步骤适用于该画布。

1. 选中 `I1` 全量微调方案。分别应用“单卡 3 周极限模式”和“资源充裕模式”，各获取一次情境化建议，比较诊断和实验规模。
2. 采纳一条建议。点击新节点查看高亮切面，再点击入边查看演化推理、触发来源和时间编号。
3. 为一个失败分支选择“受限于条件”或“已证伪放弃”并填写原因。在相邻活跃想法上重新获取建议，观察负向记忆的影响。
4. 从画布打开研究简报，核对路径节点，生成带个人约束与文献引用的 Markdown。

演示文献为 [MulT（Tsai et al., 2019）](https://aclanthology.org/P19-1656/) 和 [LoRA（Hu et al., 2021 年预印本）](https://arxiv.org/abs/2106.09685)。图中显存不足的记录属于演示场景。

## 前端构建

在 `frontend` 目录执行 `npm.cmd run build`，会先进行 TypeScript 检查，再生成 `dist/`。构建完成后，单独启动 Flask 即可通过 [5000 端口](http://127.0.0.1:5000/) 打开整个工作台。
