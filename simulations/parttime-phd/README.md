# 在职博士三组对照实验

在仓库根目录用 Python 3.10 或以上版本运行。框架使用 Python 标准库。已设置 `DEEPSEEK_API_KEY` 时，程序从环境读取密钥，否则在终端隐藏输入。

```powershell
python -m backend.wiki_state.parttime_experiment --output output/parttime-phd-run --fallback-judge-model deepseek-flash
```

省略 `--output` 会自动创建独立结果目录。默认读取本目录的 `scenario_parttime_phd.json`。可用 `--scenario` 指定同格式的场景。终局探针的时间必须在最后一轮写入之后。

三组默认共用 `deepseek-flash`，可用 `--model` 指定。默认裁判为 `deepseek-chat`。上面的命令允许在 API 明确拒绝该模型名时改用 `deepseek-flash`，报告会记录请求模型、替代模型和切换原因。省略 `--fallback-judge-model` 可严格使用指定裁判。

连接或校验失败后，用同一个输出目录续跑。程序核对场景和模型配置，复用已提交的轮次及已保存的原始回答。

```powershell
python -m backend.wiki_state.parttime_experiment --resume --output output/parttime-phd-run --fallback-judge-model deepseek-flash
```

## 实验条件

| Agent | 写入 | 每道探针可读的内容 |
| --- | --- | --- |
| RawChatAgent | 按时间保留用户和助手原话 | 完整历史 |
| StaticAppendWikiAgent | 按 `domain_hint` 把用户原话追加到科研或工作 Markdown | 两份静态 Markdown |
| StateAdjudicatedWikiAgent | 技术方案、写作产出和时段承诺分别存入 `experiment_plan`、`writing_milestone` 和 `schedule_commitment`。工作占用与科研窗口冲突时，裁决将受影响的时段承诺标为 `IMPACTED`，并记录占用来源 | 每题均根据当前问题、目标域条目与共享资源调用模型生成回答。只有问题明确依赖旧条目时，才向回答模型提供相应的前提纠错依据 |

状态 Schema 与确定性校验见 [state_engine.py](../../backend/wiki_state/state_engine.py)。三个核心提示环节沿用 [prompts.py](../../backend/wiki_state/prompts.py) 的抽取、裁决和读取契约。读取环节细分为领域路由、前提审核和回答。每个探针使用同一份写完的状态，回答与评分标准均不加入历史。所有 JSON 调用启用 JSON Mode，首次请求失败后最多重试两次。

## 阅读结果

| 产物 | 内容 |
| --- | --- |
| `experiment_report.md` | 四类错误的通过数、逐项归因、原始回复、三组每题平均输入 token 数及最终科研 Wiki 全文 |
| `answers.json`、`judge_results.json` | 原始回答及逐项机器可读评分 |
| `probe_usage.json` | 按探针和 Agent 保存的 API 输入 token 用量及调用阶段 |
| `logs/turn_<id>/` | 本轮 `ops.json`、`reasoning.txt`、`Research_Wiki.md` 快照 |
| `state_store/`、`wiki_views/` | 科研、工作和共享资源的最终 JSON 与 Markdown |
| `revisions/` | 每次提交的完整状态、抽取证据和裁决记录，可逐轮追溯 |
| `static_research.md`、`static_work.md` | 静态追加组使用的两份原文 |
| `run.json`、`scenario.json` | 运行配置、场景指纹及输入副本 |

裁判在同一批请求中按匿名候选逐项评分。P1 的第一项判据计入断点丢失，第二项计入资源盲规划。资源盲规划还包括 P4，分母为 2；其他三类的分母各为 1。一道探针的全部判据均通过才计为整题通过。

平均输入 token 数按每个 Agent 回答一道探针所用的全部 API 调用合计，再对各题取平均。状态裁决组包含路由、前提校验和最终回答；若发生重试，也计入接口报告的输入用量。写入阶段与裁判阶段单独执行，不计入此指标。
