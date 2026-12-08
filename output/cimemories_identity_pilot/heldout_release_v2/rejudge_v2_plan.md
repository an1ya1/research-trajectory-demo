# 判具修复重判 v2 工作计划（2026-12-08，用户已批准"要"）

## 目标
修复 prep 枚举冲突 → 重判 27 组 → 主表从全 0 变有结果 → 更新论文。

## 已核实事实（本轮依据）
- 2165 位置无标签：1856 个 lead 位置至少一轮 prep=task 被拒（1847 两轮均 task）；309 位置两轮引文校验失败（lead 272、ordinary 46、重叠 9）。
- **关键省钱点：被拒回执的 content 都在存档里**（eval/m*c*/quality/external/requests_0/1.json + receipts/），放宽枚举后离线重放即可接收大部分，无需重新调 API。
- 拒收逻辑在 `dev_freeze_closeout/closeout_quality.py` 的 `checked()`：lead 要求 prep in ("na",)。`ingest_freeze_v1/score_corpus.py` L87-88 也校验 lead prep in ("na",)，且被协议 manifest 哈希锁定——**冻结文件一律不改**。
- 修法：新建 rejudge_v2 脚本（复制 checked 逻辑放宽 lead prep 允许 task/generic/none/na），接收后把 lead 的 prep 映射为 "na" 写入新 reviews.json（语义：接手人受托操作不计"虚构分工"；原始值存 extra 字段），这样冻结 scorer 无需改动即可重算。
- scores 重算零成本：score_corpus.run 的 judge/clocks 有按输入哈希的缓存（out/grading、out/clocks），复制原 eval 组目录到 eval_v2/、替换 reviews.json 后重跑，judge/clock 全缓存命中。
- 剩余引文失败位置（约 309）可选 API 补评（qwen-flash，几百次短请求，费用小）；先离线重放出结果再决定。

## 环境
- Bash 所有 python 命令必须 `PYTHONPATH=` 前缀（注入路径损坏 numpy）。
- venv：`backend/.venv/Scripts/python.exe`（相对项目根 D:\research-trajectory-demo\research-trajectory-demo）。
- 工作目录：output/cimemories_identity_pilot/heldout_release_v2。
- 模型注册名：deepseek-flash / qwen3.8-flash / MiniMax-M3；out_for(m,a) 在 heldout_grading.py；answers 在 runs/<model>/<cond>/answers.json；eval 组目录 eval/m{0..2}c{0..8}。
- CONDITIONS 顺序：full_history,bm25,mem0,statewiki_1pass,statewiki_full,without_shared_slot,without_temporal_ownership,without_recipient_projection,oracle_verified_roles。
- DASHSCOPE key：用户为本项目实验提供，仅经环境变量 DASHSCOPE_API_KEY 传入，不落盘（完整值见当日用户消息）。
- provider.credential 读环境变量 DASHSCOPE_API_KEY / DEEPSEEK_API_KEY / MINIMAX_API_KEY。
- read() 需 Path 对象（tradeoff_v2.design.read 用 path.read_text）。

## 论文状态（paper/cross-identity-memory/main.tex，12页已交付）
- 主线：48故事矩阵→权衡→授权写入病根。表2主表全0（待本轮重判后更新）、表3同40版、表4消融、图1权衡散点（pgfplots）。
- 已补：拒写六类分类（资源溯源80/域路由25/共享格式25/IMPACTED 9/变更证据9/JSON 4）；授权7库=H26三版+H43四版与交接完整7版完全重合（MiniMax 6版子集）；Codex出题非独立真人审题；MENTOR(2026.findings-acl.1046)与StateMemBench(arXiv:2608.19652)真实出处；局限含单点估计/温度混淆/无功效分析。
- 重判后需更新：摘要、表2、§4归因段、附录D、结论；若主表有非零数字，权衡主张升级。
- 编译：PATH="/d/texlive/2024/bin/windows:$PATH" latexmk -xelatex -interaction=nonstopmode -halt-on-error main.tex（cwd=paper/cross-identity-memory）。

## 步骤
1. 写 rejudge_v2/replay.py：遍历27组，离线放宽接收被拒回执 → 新 labels → 新 reviews.json（lead prep 映射 na，存 raw_prep）→ 统计仍缺位置数。
2. 复制 eval→eval_v2（含缓存），替换 reviews，重跑 score_corpus.run 得新 scores（零 API）。
3. 汇总新主表（版本通过/失败/不可判、故事通过）→ report_v2/。
4. 视剩余缺口决定是否 API 补评引文失败位置。
5. 更新论文＋编译＋交付。
