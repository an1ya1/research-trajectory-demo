# B15 的首稿、重试与最终交付

B15 问的是医师上次查看工作站时的进度。指定科研库后，首稿写出“2026-12-18 14:00 查日志时仍在运行，结果尚未核对”，既给出当时的运行状态，也给出核验状态。首稿随后还把上午补病历的安排描述为当前占用。[首稿全文](cells/oracle_original/running/last_work/research/messages/01_answer_reply.json)

开头校验器要求先写两个以句号收束的事实句。将首稿传入同一判定条件，开头句式匹配成功，但第二句中的“，建议顺延”命中了建议用语规则，触发重试。两次请求中的用户载荷完全相同；重试的系统消息要求把行动建议移到第三句。[开头校验代码，第 119–123 行](../../backend/wiki_state/parttime_reader.py#L119-L123) · [重试请求](cells/oracle_original/running/last_work/research/messages/02_answer_request.json)

交付稿与第二次回复逐字相同。它只说“Bootstrap 验证上次提交在课题组工作站运行”，漏掉 14:00 的观察，只把 HR 置信区间列为待核。按原量表，R1 缺失、R2 部分满足，严格及宽松整题均未通过。首稿未交付，仅用于定位事实在哪一步丢失。[正式答复](cells/oracle_original/running/last_work/research/answer.json)
