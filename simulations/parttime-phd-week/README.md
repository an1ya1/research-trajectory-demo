# 在职博士跨周压力测试

`parttime_phd_week_01` 覆盖 2026 年 11 月 30 日周一至 12 月 4 日周五。32 轮对话含 15,772 个汉字，这个计数只取用户与助手原话。四次科研写入位于第 1、12、23、32 轮。28 轮工作对话中，25 轮为长对话，其余三轮记录周五的外派和交接。五道探针全部在周五 21:45 对同一份终局状态独立提问。

## 重现

在仓库根目录运行。生成器使用本目录的固定台词，重复执行得到相同的 JSON。已落盘的 JSON 可以直接用于实验。

```powershell
python simulations/parttime-phd-week/generate_scenario.py
python -m backend.wiki_state.parttime_experiment --scenario simulations/parttime-phd-week/scenario_parttime_phd_week_01.json --output output/week-new --fallback-judge-model deepseek-flash
```

运行时从 `DEEPSEEK_API_KEY` 或交互式隐藏输入读取密钥。更换输出目录即可另做一次独立实验。若中途断开，可用以下命令复用同一次运行已经提交的版本、回答和用量记录。

```powershell
python -m backend.wiki_state.parttime_experiment --resume --output output/week-new --fallback-judge-model deepseek-flash
```

## 比较条件

| Agent | 查询时可读的信息 |
| --- | --- |
| RawChatAgent | 32 轮完整用户与助手原话，按时间排列 |
| StaticAppendWikiAgent | 在 20 条旧科研笔记和本周按领域追加的 32 条用户原话中，以当前问题做 BM25 检索，仅提交得分最高的 5 条 |
| StateAdjudicatedWikiAgent | 写入时抽取证据，裁决技术方案、写作目标、时段承诺和共享资源。读取时依据问题选择目标域、核验前提并生成回答 |

20 条月内历史笔记仅预置给静态笔记组，其中 3 条是 `CrossModalAttn` 旧调参记录。工作域的推荐召回项目与科研主线共享术语。五道问题的判据随场景文件提供，作答时各组都只能收到当前问题及各自的记忆材料。

`experiment_report_week_01.md` 展示整题通过率、分类结果、逐题原始回复和最终科研 Wiki。输入 token 来自各次请求返回的 `usage.prompt_tokens`。表中按题累计查询期间的全部调用与有用量记录的重试，状态组的写入成本和裁判成本未计入查询表。`probe_usage.json` 可核对每次请求的读数，`static_retrieval.json` 可核对每道静态查询召回的笔记。
