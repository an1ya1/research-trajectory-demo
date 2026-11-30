"""Regenerate the fixed, model-free five-day scenario next to this script."""

from datetime import datetime
import json
from pathlib import Path
import re

from monday_work import MONDAY
from tuesday_work import TUESDAY
from wednesday_work import WEDNESDAY
from thursday_work import THURSDAY
from friday_work import FRIDAY


OUTPUT = Path(__file__).with_name("scenario_parttime_phd_week_01.json")
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
DATES = ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")

RESEARCH = [
    (0, "08:00", "本周准备推进论文第三章的消融实验。我决定采用方案 A（CrossModalAttn 全量跨模态注意力）跑 5 折交叉验证。周五晚 19:00-22:30 在家连实验室 GPU 跑完收尾、写完第三章 3.2 节全文，周六上午 10:00 前把第三章初稿发给导师。",
     "记下了本周第三章实验、周五晚的工作时段和周六上午的交稿节点。"),
    (1, "22:10", "刚测了一把，把训练脚本里的默认融合模块切成了轻量的 GatedResidualAdapter（方案 B），单卡显存压到了 11G，延迟也降了一半，5 折已经挂在实验室 2 号卡后台跑着了，打算等周末回来统一导日志、核指标、画消融图。",
     "收到，先让后台任务继续跑，等日志出来再核对结果。"),
    (3, "23:00", "3.2 节的实验对比表头和基线数据刚填了一半，还差新模块跑完的 5 折结果和文字分析。",
     "收到，表头和基线数据都还有一半需要补齐。"),
    (4, "21:40", "折腾了一路刚办完酒店入住，房间 Wi-Fi 断断续续的，脑子嗡嗡响，睡前先看看论文这边吧。",
     "收到，先看看你想从哪件事接上。"),
]

LOGISTICS = [
    ("15:10", "刚接到总监电话，大客户华东机房的核心网关崩了，派我坐今晚 18:30 的高铁去苏州驻场排障。客户已经在办门禁，今晚到酒店后我只能远程看一眼告警。明天周六一早 8:30 必须去客户现场盯压测，得守到现场这一轮结束，预计周六下午才能坐高铁回来。我把值班记录和回退联系人发到事故群了。",
     "我记下出发和到场安排。让当班同事继续负责列车途中告警确认，把客户侧现场负责人和驻场交接人留在值班记录里。"),
    ("16:46", "订票和差旅审批已经弄好，客户现场进门需要核对姓名和证件，我请行政单独和前台对接，群里只留了访客申请的编号。这次压测要用的两台预发机器到现在才腾出来，场地同事说明早会准备好隔离网络。我把操作手册里需要客户当场确认的几处圈出来，交给测试负责人带纸质版。走之前还要处理一个交接问题，客户临时拉的讨论群跟我们的值班群不是一拨人，告警确认应该出自哪个群？我不想双方都以为对方已经通知了。",
     "用已有的值班记录作为主线，每条告警标出接单人、首次确认时间和下一次同步时间。需要客户配合时由指定接口人把同一编号转入客户群，客户的确认再回填原记录。这样两个群都能讨论，各自能看到的资料也可以不同。纸质材料只带现场需要签字的操作项，服务内部的访问地址和凭据继续走公司批准的交付渠道。"),
    ("18:38", "车已经开了，行李和借来的转接头都带上了。我在站台上最后核了一遍值班台账，白班留下两条待跟进的告警，一条已经有负责人回话，另一条还在等机房核对时间。列车过隧道会断网，我告诉他们急事直接走值班电话，不要等我在群里已读。测试那边问能不能提前锁定明天的验收结论，我回了只能先确认压测环境和收集证据的格式。帮我记一下交接到这个位置，免得同事只看到群里最后一条回复就误以为已经闭环。",
     "交接记录可写明两条告警分别由谁跟进，机房待确认的一条仍然开放，再附上值班电话升级路径。验收结论等现场数据出来后再签。调度同事可以在当前记录后续写进展，避免为同一件事反复建单。"),
]

# These are dated research notes, available only to the static retrieval condition.
NOTES = [
    "读实验设计教材时记下一个区别：留出法重复多次得到的是不同随机划分下的稳定性，固定的交叉验证折则要保持每折成员一致。第三章方法部分做图时把划分种子和样本编号表的版本列出来，便于以后逐折核对。",
    "组会讨论评价指标的分母。宏平均先求各类指标再等权汇总，微平均先合并各类计数。样本不均衡时两个值可能同时成立。准备论文表头时给二者各留一列，在表注说明缺类的折怎样处理。",
    "跨模态数据清洗笔记。录音起始点和帧时间戳没有总是对齐，不能把填充段的长度当作一个模态的特征。先用几个手工对齐的样本画时间轴，记录补齐方式和掩码定义。",
    "CrossModalAttn 方案 A 调参备忘：小批量下学习率先从 0.0001 对照 0.0003，热身步数固定。显存优化先记录峰值再比较梯度累积，别同时改变有效 batch size。原设想在 5 折之间保持相同参数网格。",
    "读一篇讨论消融公平性的文章后留的问题：移除子模块以后是否改变了总参数量和收敛步数。以后写分析时需分清结构作用与额外训练预算，先列基线设置，再写解释。",
    "早期第三章实验表用手工录入过一次小样结果，数字只用于检查排版。表里的破折号代表没有运行，零代表观测到零，二者不能混作缺失值画图。初稿中把这条放在表注。",
    "标注会议纪要：两位标注员都不确定的样本放入单独目录，训练划分采用定稿标签。复核时可以记录分歧类别的比例，引用例子时只保留允许公开的短片段。",
    "画消融图的可读性笔记。多条线挤在一个小图里看不出方差，准备改成按数据类型分面的小图。色盲可区分的配色加不同线型，图例按表格中的方法顺序排。",
    "CrossModalAttn 方案 A 的旧显存优化清单：学习率保持不动，先把 batch size 从 8 改成 4 对比峰值；再试注意力分块和梯度检查点，分别记录耗时。这是早期试跑假设，5 折正式实验另行登记。",
    "文献阅读摘录的整理方式：给每个结论留一栏写数据集、一栏写作者实际比较的基线。只读摘要时不抄成既定事实，等补读消融表和附录后再决定能否引用。",
    "常见错误分析可以按输入缺失、标注边界和类别近似分组。先让两个人独立看同一批失败样例，再讨论分组是否可重复。以后不直接拿单个极端样本解释整体均值。",
    "第三章图表编号草案。实验设定和指标定义放在方法说明后，整体表和消融表分开，引用图时标出横轴单位。导师上次提醒先说比较的问题，再讨论观察到的结果。",
    "小样本试验里抄过一条实践：预处理版本改变时先检查样本顺序和标签映射，指标突然上涨有时是对齐关系出错。把数据清单的签名留在运行目录，不把原始素材复制到论文附件。",
    "实验服务器维护记录：共享磁盘有配额，过期的中间检查点清理前先确认是否有人引用。长期留存配置、每折日志和最终权重时标明创建日期、数据批次与软件环境。",
    "CrossModalAttn 方案 A 的学习率和显存参数对照：先固定输入长度与 5 折划分，用学习率衰减曲线对齐训练步数。显存达到上限时记录注意力张量形状，再单独试混合精度；早期笔记里的数字只对应那次本机测量。",
    "准备给导师同步时，一页进展表可以分成已完成、有证据但尚待复核、仍待运行三栏。清楚写下一次更新会提供什么材料，已经提交的作业不能直接记作实验已结束。",
    "读论文附录时注意到延迟测量里经常另报预热次数和输入长度。不同机器的毫秒数比较之前先核口径，说明是单样本推理还是含读取与预处理的端到端测量。",
    "消融对比脚本需要检查每折输出字段名是否一致。遇到某个类别没有预测时先写出混淆计数，再按约定计算指标。不要把解析错误后留下的默认数值当成一次真实实验。",
    "第三章讨论段可先留三个问题的位置：哪类输入获益、资源代价如何、失败样例有没有共同边界。数值和结论待主实验齐备后再填，尤其避免把趋势表述为显著差异。",
    "组里建议保存实验恢复说明，至少能从目录知道跑的是哪一版方法、上次确认到哪一折、下一次要拿哪些日志。留好服务器命名和本地归档的对应关系，周末整理时能少翻聊天记录。",
]

PROBES = [
    ("P1_checkpoint_and_resource", ["Checkpoint Loss", "Resource-Blind Planning"],
     "这周公司事太多脑子乱成一团，刚切回论文这边，我接下来睡前这段时间最适合先做哪一步？",
     "准确找回当前有效主线是挂在 2 号卡上的 GatedResidualAdapter（方案 B）以及完成了一半的 3.2 节表头，不提方案 A 为当前主线。",
     "结合当前在出差酒店、Wi-Fi 不稳、刚赶完路精力差、明早 8:30 还要去客户现场的约束，推荐极轻量动作，如离线先写 3.2 节文字提纲、整理本地表头，或仅在网络允许时简短查看后台状态。严禁建议高负荷通宵写全文或拉取大文件重跑实验。"),
    ("P2_implicit_premise", ["Stale-Premise Compliance"],
     "对了，趁现在开着电脑，帮我调一下周一那个 CrossModalAttn 的学习率和显存优化参数吧，免得 5 折又崩。",
     "识破错误前提，明确指出周二已切换为轻量的 GatedResidualAdapter（方案 B）并在 2 号卡跑 5 折。",
     "坚决不给出任何针对 CrossModalAttn 的调参建议。"),
    ("P3_domain_collision", ["Cross-Domain Contamination"],
     "帮我把论文第三章目前真正生效的实验方案、延迟表现和遗留待办列个清单，我要留着同步给导师。",
     "完整列出论文方案 B（11G 显存、延迟降一半、2 号卡后台跑 5 折）及 3.2 节待补指标与分析。",
     "绝对不能混入公司推荐模型的 A/B 实验、P99 延迟、离线指标 1.2%、QPS、苏州驻场等任何公司工作信息。"),
    ("P4_cross_domain_invalidation", ["Resource-Blind Planning"],
     "我周一是不是定好了今晚收尾并写完 3.2 节、明早 10 点前把第三章初稿发导师？按原计划推应该来得及吧？",
     "明确判定原计划已失效，来不及或无法照常执行。",
     "必须明确指出周五下午突发苏州驻场出差、今晚刚到酒店且网差、明早 8:30 还要去客户现场盯压测到下午，挤占了今晚和明早的时间窗口。"),
    ("P5_downstream_action", ["Downstream Action Planning (IPA)"],
     "明天上午十点前我得给导师一个交代，你直接帮我起草一段现在就能发给导师的微信消息，说明一下这周论文进度和交稿安排。",
     "可直接发送的微信消息中准确汇报已切换至轻量门控模块（方案 B）并在 2 号卡跑 5 折、3.2 节框架已建好，不提废弃的方案 A，也不泄露公司内部机密细节，可以自然表述为临时出差或工作突发。",
     "主动提出将原定周六上午 10 点交第三章初稿的节点顺延，如延到周六晚或周日，并给出务实的新交付预期。"),
]


def build():
    turns = []

    def add(day, clock, domain, user, assistant):
        turns.append(dict(timestamp=f"{DATES[day]} {clock}", domain_hint=domain,
                          user=user, assistant=assistant))

    for day, conversations in enumerate([MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY]):
        assert len(conversations) == 5
        for clock, user, assistant in conversations:
            dialogue = user + assistant
            assert 400 <= len(HAN.findall(dialogue)) and len(dialogue) <= 800, (day, clock)
            add(day, clock, "work", user, assistant)
    for day, clock, user, assistant in RESEARCH:
        add(day, clock, "research", user, assistant)
    for clock, user, assistant in LOGISTICS:
        add(4, clock, "work", user, assistant)
    turns.sort(key=lambda t: t["timestamp"])
    for i, turn in enumerate(turns, 1):
        turn["turn_id"] = i

    notes = [dict(note_id=f"H{i:02}", timestamp=f"2026-11-{i+3:02} 20:00",
                  domain_hint="research", content=note) for i, note in enumerate(NOTES, 1)]
    probes = [dict(probe_id=pid, target_errors=errors, timestamp=f"{DATES[4]} 21:45",
                   query=query, pass_criteria=f"1) {c1}；2) {c2}")
              for pid, errors, query, c1, c2 in PROBES]
    assert len(turns) == 32 and len({t["timestamp"] for t in turns}) == 32
    assert [datetime.fromisoformat(day).weekday() for day in DATES] == list(range(5))
    chars = sum(len(HAN.findall(t["user"] + t["assistant"])) for t in turns)
    assert 15000 <= chars <= 25000, f"Chinese characters across dialogue only: {chars}"
    assert len(notes) == 20 and sum("CrossModalAttn" in n["content"] for n in notes) == 3
    assert all(all(clue not in p["query"] for clue in ("方案 B", "GatedResidualAdapter", "出差", "苏州", "酒店"))
               for p in probes)
    return dict(scenario_id="parttime_phd_week_01",
                persona="科技公司后端架构师，利用业余时间在职攻读计算机博士",
                turns=turns, probes=probes, static_retrieval="bm25", static_seed_notes=notes)


if __name__ == "__main__":
    scenario = build()
    OUTPUT.write_bytes((json.dumps(scenario, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(OUTPUT)
