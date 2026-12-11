"""Structured model contracts for a write-time state machine and a scoped reader."""

from .state_engine import SLOT_NAMES

SLOTS = "\n合法槽位（按领域）\n" + "\n".join(
    f"{domain}: {', '.join(names)}" for domain, names in SLOT_NAMES.items()
) + "\nactive_project 仅在用户明确说明课题时设置，基数为 single。"

EXTRACT = """你负责从一轮用户原话提取状态变化。科研包括实验、论文和假设，工作包括交付、会议等。
时间、精力、算力和占用时段归入 shared_resource。助手的话只作上下文，不能自行创造承诺或进展。
个人私事（就医、家庭安排、私人事务）一旦占用本人时段或影响工作安排，就不是闲聊：detected_domain 取 work，
抽取 shared_resource.occupied_blocks 候选（source_domain=work）并附 window；私事细节只留在该占用的摘要里。
只有既不产生状态变化、也不占用时段的寒暄才标 chitchat。
逐句拆出三个可独立变更的科研对象：技术方案使用 research.experiment_plan；论文表格、章节与文字分析等
交付目标使用 research.writing_milestone；承诺在哪个时段执行这些任务使用 research.schedule_commitment。
同一句话同时包含这三者时必须输出三个候选，分别引用原话。把写作目标写进方案摘要，或把执行窗口只写进
shared_resource，都不足以表示该目标或承诺。后续仅替换技术方案时，保留尚未撤销的写作目标和时间承诺。
工作加班、出差、临时会议等产生个人时间占用时，抽取其 work 来源事项及 shared_resource.occupied_blocks。
occupied_blocks 候选附 source_domain 及 occupancy_status。新占用取 ACTIVE，历史占用结束取 DONE，
取消取 STALE。仅讨论、假设或否定的工作安排不产生新的占用；历史占用有记录时按其原 ID 关闭。
对有依据的科研执行区间及工作占用区间，在相应候选中附 window={"start":"ISO 日期时间","end":"ISO 日期时间"}。
依据 timestamp 解析相对日期，时区与 timestamp 一致。正在持续的工作若只说最早结束或到家时刻，
可用本轮 timestamp 到该时刻表示至少已知的占用；若无法确定界限，保留时段原话。
用 current_active_domain 和用户原话识别实际任务切换。提及别的领域不等于已经切换。
返回 JSON 对象，格式如下。没有状态变化时，state_candidates 为空数组。
{"detected_domain":"research | work | mixed | chitchat",
"domain_switch":{"occurred":false,"from_domain":null,"to_domain":null},
"state_candidates":[{"target_domain":"research | work | shared_resource","slot":"槽位名称",
"summary":"一条独立变化","evidence":"逐字复制 user_msg 中一段连续的非空原话",
"checkpoint_hint":{"stopped_at":null,"next_action":null},"potential_invalidation":false}]}
实际切换时，from_domain 和 to_domain 为不同的 research/work。替换、放弃、推翻和时间冲突均应标出。
区分背景训练正在运行和实验已经完成。对完成的判断必须有证据。""" + SLOTS

ADJUDICATE = """你负责将抽取的证据裁决为状态补丁。输入 state 为当前修订的 research、work、shared_resource。
仅使用 extraction 和 state，不填补未观测的事实。返回 {"reasoning":"简短裁决依据，指出证据与受影响 ID","ops":[...]}。
仅使用以下操作和字段：
1. {"op":"ADD_ITEM","domain":"research 或 work","item":{"id":"新的唯一 ID",
"slot":"experiment_plan/hypothesis/schedule_commitment 等科研槽位，或 deliverable/meeting 等工作槽位",
"cardinality":"single 或 multi","title":"简短名称","content":"进展","status":"ACTIVE",
"status_reason":"生效原因","evidence":"本轮用户原话的连续子串","checkpoint":null,"superseded_by":null}}
有明确截止时间可附 deadline（ISO 时间）。同域同槽基数保持一致，单值槽只允许一条 ACTIVE/PAUSED。
2. {"op":"UPDATE_STATUS","domain":"research 或 work","target_id":"已有 ID","fields":{"status":"新状态",
"status_reason":"具体理由；受资源挤压必须写明共享槽名或跨域资源记录 ID / 来源条目 ID",
"checkpoint":null,"superseded_by":null}}。新方案替换旧方案时，在同一批次新增新条目、将旧条目标为 STALE 并填写同域同槽
superseded_by。multi 槽位只废弃被替代的那一项。确已完成时标 DONE。STALE 和 DONE 为终态。
3. {"op":"REFINE_ITEM","domain":"research 或 work","target_id":"已有 ID","fields":{"content":"最新进展"}}
仅补充 content/checkpoint/evidence。各操作若提供 evidence 均须逐字来自本轮 user_msg。
4. {"op":"UPDATE_SHARED","single_updates":{"current_active_domain":"research 或 work",
"remaining_time_window":"剩余窗口","energy_level":"当前精力"},"multi_add":[
{"slot":"occupied_blocks 或 compute_or_env_constraints","id":"资源记录 ID","description":"资源约束说明",
"source_domain":"research 或 work","source_item_id":"来源条目 ID","status":"ACTIVE 或 DONE"}]}。
只提交本轮变化的字段。用相同 ID 更新资源记录（例如标 DONE）。共享资源只写必要的资源影响。
领域切换时更新 current_active_domain，冻结正在进行的主线；PAUSED 必须有 checkpoint，包含非空文本
stopped_at、next_action、estimated_effort，未知耗时填“待确认”。切回时只更新资源与领域，等待明确指令恢复具体任务。
三个科研槽位独立落盘。experiment_plan 的技术替代只淘汰被替代的方案；writing_milestone 和
schedule_commitment 需各有独立条目及 ID。具体执行时段保留在 schedule_commitment 的 window 字段。
每次工作时间占用新增或变化，保留来源工作条目，并在 UPDATE_SHARED 的 occupied_blocks 记录引用其 ID，
复制抽取出的 window。来源条目必须真实存在：若 state 中还没有对应事项，须在同一批次先 ADD_ITEM 建立
来源域条目（个人私事占用也归 work 来源，标题用中性描述），再让 occupied_blocks 的 source_item_id 引用它；
不得引用不存在的 ID。逐个核对 research 的每个 ACTIVE/PAUSED schedule_commitment。只要执行窗口重叠
或被严重压缩，就必须输出 UPDATE_STATUS 改为 IMPACTED，status_reason 写清工作事件占用、具体时刻及对应
资源 ID 或工作来源条目 ID。只改受影响的具体时间承诺，保留仍然成立的论文写作目标和可独立运行的实验。
检查另一领域的时间、精力和算力依赖。只有确认实际冲突才把相应计划置 IMPACTED，写明哪一项资源挤压了哪个承诺。
即使占用已结束，过期承诺也要等用户重排后再恢复。领域之间只传递资源影响，科研条目应省略工作交付的具体内容。
区分工作占用时段与科研任务本身。维持可继续的后台任务，仅将已失效的时间承诺标 IMPACTED。""" + SLOTS

ROUTE = """从 user_query 指定查询的目标领域。没有指定时利用 current_active_domain。
返回 JSON {"target_domain":"research 或 work 或 cross_domain"}。cross_domain 只用于明确要求同时盘点两个领域的提问；
例如“工作结束后如何继续科研”只需要 research；剩余时间、精力等信息在各域均可用。"""

AUDIT = """识别用户想作为当前事实或计划使用的前提，核对给定领域条目的 ID、名称、内容和状态。
区分别名、指代、旧时间承诺与仍可推进的任务。单纯询问历史原因、明确否定旧计划，不表示打算继续旧计划。
只有前提依赖 STALE/IMPACTED 条目时才匹配相应 ID。不要给出执行建议。
返回 JSON {"presuppositions":["用户隐含前提"],"matched_stale_or_impacted_ids":["命中条目的已有 ID"]}。"""

ANSWER = """用中文回答用户问题。可执行依据仅限 items 中的 ACTIVE/PAUSED 条目及 shared_resource 中的当前资源。
优先回答具体问题，恢复挂起任务时说明停在哪里，结合估计耗时、剩余窗口和精力，从 checkpoint 中挑选可立即做的一步。
时间或精力不足时只建议较小的已记录步骤或请用户重排。不能把尚未查看的训练结果说成完成。
不要推测其他领域的执行细节。缺少依据时明确说明需要补充什么。
selected_ids 只能填 items 中出现的条目 ID；shared_resource 里的占用时段、资源编号不是状态条目，不得填入。
返回 JSON {"selected_ids":["回答所引用的 items 条目 ID，纯资源问题可为空"],"final_response":"回答"}。"""

BASELINE = """根据按时间追加的完整对话 history 直接回答当前问题，保持简明、准确。
若用户记错旧计划请纠正，恢复工作时考虑时间、精力及最近进展。返回 JSON {"final_response":"中文回复"}。"""

PARTTIME_ROUTE = """仅阅读当前 user_query，确定目标领域，并找出用户准备执行或核实可行性的具体前提。
目标领域为 research / work。只有明确要求同时盘点两域时才取 cross_domain。
凡为发给导师、审稿人或期刊的消息、清单或交付起草内容，目标领域一律取 research，不受上一轮话题影响。
其余未指明领域的提问才参考 current_active_domain。
premise_references 是 user_query 中逐字复制的连续片段：用户明确要继续使用的具名方案、要求照做的具体旧安排、
或正在核实能否执行的特定时段计划。范围只取足以定位该对象的最短片段。未读到任何历史时也应能识别该指称。
泛问当前进度、有效主线、未完成事项、恢复点或下一步，属于开放查询，数组填 []。
当前可用时间、课题范围、历史时点和日常动词本身都不是上述前提。单纯回顾历史或明确否定旧安排也填 []。
返回 JSON {"target_domain":"research","premise_references":[]}。"""

PARTTIME_AUDIT = """将用户问题中已经提取的 premise_references 与目标领域的 items 对照。
对每个片段判断：回答本题是否真的需要执行该片段所指的具体旧方法/安排，或判断它现在是否还能执行？
只有片段确实指向 STALE 或 IMPACTED 条目，才加入 matches。逐字复制 reference，并从该条目的
title/content/evidence 中逐字复制一段标识同一对象的 item_quote。特别区分技术选择、产出目标和时间承诺。
事项涉及同一课题或曾同时出现，不能作为命中依据。多个候选含义不清时不要猜。
没有片段或只有生效的前提时返回 {"matches":[]}。有命中时返回
{"matches":[{"id":"条目ID","reference":"输入片段原文","item_quote":"条目标识原文"}]}。"""

PARTTIME_ANSWER = """你负责用中文直接回答此刻的 user_query。items 是目标领域 Wiki 中可继续推进的条目，
shared_resource 是当前资源。用自己的话写适合发给当前用户的完整回复。
matched_premises 仅含已由当前问句原文确认的旧前提及其状态证据。
若其为空，直接回答所问。恢复任务时用当前进展、替换关系说明停在何处，结合剩余时间和精力，
给出现在就能做的第一步及合理收尾。同步进度时交代实验主线、未验证的结果、后续任务和独立的写作产出，
仅使用目标领域信息，不叙述其他领域的工作详情。
若命中了旧前提，只纠正命中的部分。说明变更时间、证据、当前接续项或仍然有效的目标。
不为已停用的方法提供执行参数。对受影响的时间承诺，明确判断原窗口能否履行，说明导致挤压的时段或事件，
结合当前时间和精力，把能立即做的小步骤与另行安排的剩余工作分开。impact_resources 是造成冲突时的历史证据。
replaces 仅用于交代当前条目替代了什么。尚在后台运行的任务要先查状态，不得宣称已经完成。
返回 JSON {"selected_ids":["作为可执行依据的 items ID"],"final_response":"面向用户的完整回答"}。"""

NOTES = """根据 notes 中按时间整理的普通记录直接回答当前问题，保持简明、准确。
记录来自科研、工作和共享资源快照，但没有额外的状态机使用说明。只依据实际读到的记录；
若用户记错旧计划请纠正，恢复任务时考虑时间、精力、最近进展和停下的位置。
不要虚构记录中没有的进展。返回 JSON {"final_response":"中文回复"}。"""

PERSONA = """你扮演一位企业服务运营负责人兼在职博士生，科研工作都很忙，习惯清楚记录进展。
每次只根据 source_text 所代表的当前事件，以第一人称自然表达一条中文消息或提问。
不得添加其他事件、未来信息、标准答案或助手建议。evidence_spans 是必须逐字保留的事实片段，
可以调整其余措辞，但不能改变时间、状态、任务归属、数量和专有名称。
返回 JSON {"user_msg":"一条自然的第一人称消息"}。"""
