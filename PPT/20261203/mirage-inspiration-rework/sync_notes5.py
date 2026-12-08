# -*- coding: utf-8 -*-
"""Sync speaker notes of slides 15-19 to the latest December experiments."""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

NOTES = {
    15: ("交代第 32 轮原话：索引贴在新页，原票仍夹在前一页。这一轮抽取候选为空，四个终局都没写下位置。"
         "选对工作库的回答认出登记，却补出“值班台交接登记里”“原交班簿对应页”等无据细节——论文的过度推断在记忆缺位时的活例。"
         "只补记忆消融按原话补记后，两份同域恢复答全页位；另一条出路是诚实说没记下。"),
    16: ("三行读成三道防线，数据全部来自 12 月实测：30 份归因写入 3、读取 10、生成 15、无实质错误 2；"
         "24 格实跑同域接续 4/4 选对、跨域恢复 0/4；只改选库整题 1/8 降 0/8，只补记忆升到 3/8。"
         "第三行强调同样漏一句要回溯到写入或生成，NVivo 与背景表是两种病。κ=0.91 来自跨家族复评 69 份。"),
    17: ("会上直接说：同样是最后少说了一条，沿着证据往回查，原因可以完全不同。18 份转录稿进 NVivo，"
         "用户说过、抽取器抓到了，兜底写入时丢了——要改写入。4.2 节背景表填了一半，Wiki 记着、输入看得到，"
         "模型没说——才适合改生成。只读最终回答分不出这两种情况。30 份归因表可在组内核查文档复核。"),
    18: ("这是拟议实验，尚无结果。固定 Wiki 已收到的两个答题输入，复用同一模型：先只改“何时需要查日志”的提示，"
         "保留“仍在运行”一支，检验能否同时消除对完工状态的多余怀疑、又不把旧观察当实时状态；"
         "再分别单独恢复“用户亲查日志”的来源措辞、更新周末待办旧说法。分维度计分：运行状态、结果核对、受众、新增交期。"),
    19: ("给听众十秒钟。邀请大家打出自己会保存的那句话，再追问：出处是什么？缺证据时该说什么？"
         "保存原话出处的事实，比补一个听起来合理的位置更经得起切换。"),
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
