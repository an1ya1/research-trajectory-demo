# -*- coding: utf-8 -*-
"""Sync speaker notes of slides 15/17/18/19 to the identity-switch framing."""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

NOTES = {
    15: ("交代驻场挤占的时间线：整周被工作占用，只剩半天机时，研究者沿用已记录的逐条计时方案。"
         "再问：研究者说过自己偏爱小规模实验吗？把资源条件和选择一起保存，才是可重审的记录。"
         "提出对照设想，不宣称已经验证。"),
    17: ("区分写入链与读取实验：固定已核验快照能单独观察切回科研后的读取。"
         "第 14 轮事实曾写入，答复却漏掉，例子定位到生成阶段；两位裁判意见相反后，"
         "回到原话和答案逐字核对才定位漏项。PAUSED 保存切走时的恢复点，IMPACTED 标明工作占用穿透后需重排。"
         "不串台是底线，用全事实是更高要求。"),
    18: ("这是一项拟议实验，目前没有两组结果。同一段工作挤占输入分别写两份快照，"
         "由不知组别的人工评阅者核对每条断言的证据；记录写入总量与关键事实保留率，防止少写虚降比例。"
         "再固定读取模型和问题，检验切回后能否找回驻场挤占与半天限制，是否把资源限制误写成偏好。"),
    19: ("给听众十秒钟。邀请大家打出自己会保存的那句话，再追问：这句话的证据何时失效？"
         "条件充裕后该由谁重新决定？保存资源条件加选择，比保存一句偏好更经得起切换。"),
}


def main():
    with zipfile.ZipFile(SRC) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    for slide, text in NOTES.items():
        rels_path = f"ppt/slides/_rels/slide{slide}.xml.rels"
        srels = etree.fromstring(data[rels_path])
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
    print("notes synced for 15/17/18/19 ->", DST)


if __name__ == "__main__":
    main()
