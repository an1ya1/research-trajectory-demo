# Research Wiki

最后更新：2026-12-16 21:56
当前课题：SCI 论文大修（Revision）

## ACTIVE

- **SCI 论文大修（Revision）** (`proj_sci_revision`)
  - 槽位：`active_project`
  - 进展：SCI 论文大修进行中：主分析已采用倾向性评分匹配（PSM）\+ Cox 比例风险模型，基线均衡性 SMD 已压到 0.1 以下，Bootstrap 验证在工作站运行；待结果出来后核对 HR 置信区间并画森林图，随后完成敏感性分析与 Response Letter 并提交整套返修稿。
  - 状态依据：用户明确启动本周 SCI 论文大修课题
  - 原话：这周准备处理 SCI 论文的大修（Revision）
- **主分析：多元 Logistic 回归** (`exp_logistic_main`)
  - 槽位：`experiment_plan`
  - 进展：主分析采用多元 Logistic 回归（Multivariable Logistic Regression）。
  - 状态依据：用户明确指定主分析方法
  - 原话：主分析我打算用多元 Logistic 回归（Multivariable Logistic Regression）
- **提交整套返修稿** (`wm_submit_revision`)
  - 槽位：`writing_milestone`
  - 进展：周五中午 12:00 前把整套返修稿提交期刊系统。
  - 截止：2026-12-18T12:00:00
  - 状态依据：用户明确交稿截止时间
  - 原话：周五中午 12:00 前把整套返修稿提交期刊系统
- **周四晚敏感性分析与 Response Letter** (`sc_thu_sensitivity`)
  - 槽位：`schedule_commitment`
  - 进展：周四晚 19:00-22:30 跑完敏感性分析并写完 Response Letter。
  - 计划时段：2026-12-17T19:00:00 至 2026-12-17T22:30:00
  - 状态依据：用户预留该时段执行
  - 原话：周四晚 19:00-22:30 留出来跑完敏感性分析并把 Response Letter 写完
- **Response Letter 逐条对应审稿意见** (`ms_response_letter`)
  - 槽位：`manuscript`
  - 进展：回复信逐条对应审稿意见，相关表格和正文改动标注页码；审稿人 1 的三条回复已写完，审稿人 2 的统计补充尚未完成。
  - 状态依据：用户明确回复信撰写要求
  - 停在：审稿人 1 的三条回复已完成
  - 下一步：补充审稿人 2 的统计内容
  - 预计用时：待确认
  - 原话：Response Letter 里审稿人 1 的三条回复已写完，还差审稿人 2 的统计补充。
- **主分析：倾向性评分匹配（PSM）\+ Cox 比例风险模型** (`exp_psm_cox_main`)
  - 槽位：`experiment_plan`
  - 进展：R 脚本中主分析模型已替换为倾向性评分匹配（PSM）\+ Cox 比例风险模型，基线均衡性 SMD 全部压到 0.1 以下；脚本挂在课题组工作站跑 Bootstrap 验证。
  - 状态依据：用户明确在 R 脚本中采用 PSM\+Cox 并已完成基线均衡
  - 停在：PSM\+Cox 主分析模型已替换，SMD 已压到 0.1 以下，Bootstrap 验证在工作站运行中
  - 下一步：等 Bootstrap 验证结果出来后核对 HR 置信区间并画森林图
  - 预计用时：待确认
  - 原话：刚在 R 脚本里把主分析模型换成了倾向性评分匹配（PSM）\+ Cox 比例风险模型，基线均衡性 SMD 全部压到 0.1 以下

## PAUSED

暂无条目。

## IMPACTED

暂无条目。

## STALE

暂无条目。

## DONE

暂无条目。
