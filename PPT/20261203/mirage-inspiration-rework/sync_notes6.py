# -*- coding: utf-8 -*-
"""Sync speaker notes of slides 15-19 for an audience unfamiliar with the experiments."""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

NOTES = {
    15: ("先交代设定：模拟用户是在职读博的医生，在医院工作与论文科研之间频繁切换。"
         "用户交代过票据的两处位置，助手的记忆漏记了；回答却补造了两处不存在于原话的位置。"
         "这与论文的过度推断是同一类问题。对照验证：按原话补记后回答正确答出页位。"
         "强调正确做法是缺证据时诚实说没记下。"),
    16: ("三行读成三道防线。写入防线：每条记录引用原话、校验通过才提交。"
         "切换防线：助手会顺着刚聊的话题走，时间占用要传过去、业务细节要隔开，这是我们实测的主要错误来源。"
         "评判防线：模型自评不可靠，用独立裁判加跨家族复评，一致率 κ=0.91，再逐条回溯原话定位错误环节。"
         "不讲内部实验编号，导师需要细节时再展开归档。"),
    17: ("同样少说一句，沿着证据往回查，出处完全不同。转录稿导入 NVivo：用户说过、抽取器抓到了，"
         "写入时丢了，要改写入。论文背景表：记着、看得到，回答没说，才要改生成。"
         "30 份回答逐条归因：写入 3、检索 10、生成 15、无实质错误 2。只读最终回答分不出这些情况。"),
    18: ("这是拟议实验，尚无结果。上一轮发现回答既多余怀疑已完成的状态，又把旧观察当实时状态。"
         "固定两份答题输入与同一模型：先只改状态确认提示，再分别恢复来源措辞、更新待办旧说法。"
         "分维度计分，一次只改一处，把每处改动的影响分开。"),
    19: ("回到票据的例子收束。写进长期记忆的必须是带原话出处的事实；"
         "缺证据时诚实说没记下、需要去查，比补一个听起来合理的位置更可靠。留时间给听众讨论。"),
}


def main():
    with zipfile.ZipFile(SRC) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    for slide, text in NOTES.items():
        srels = etree.fromstring(data[f"ppt/slides/_rels/slide{slide}.xml.rels"])
        done = False
        for rel in srels:
            if rel.get("Type", "").endswith("/notesSlide"):
                npath = rel.get("Target").replace("../", "ppt/")
                nroot = etree.fromstring(data[npath])
                for sp in nroot.findall(f".//{{{P}}}sp"):
                    ph = sp.find(f".//{{{P}}}ph")
                    if ph is not None and ph.get("type") == "body":
                        tx = sp.find(f"{{{P}}}txBody")
                        paras = tx.findall(f"{{{A}}}p")
                        first = paras[0]
                        for extra in paras[1:]:
                            tx.remove(extra)
                        runs = first.findall(f"{{{A}}}r")
                        if runs:
                            for extra in runs[1:]:
                                first.remove(extra)
                            runs[0].find(f"{{{A}}}t").text = text
                        else:
                            r = etree.SubElement(first, f"{{{A}}}r")
                            etree.SubElement(r, f"{{{A}}}t").text = text
                        done = True
                data[npath] = etree.tostring(nroot, xml_declaration=True, encoding="UTF-8", standalone=True)
        if not done:
            raise SystemExit(f"slide{slide} notes body not found")
    with zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            zout.writestr(n, data[n])
    print("notes synced 15-19 ->", DST)


if __name__ == "__main__":
    main()
