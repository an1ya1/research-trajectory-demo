# -*- coding: utf-8 -*-
"""Align slide-15 notes wording with the identity-switch framing."""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

TEXT = ("交代驻场挤占的时间线：整周被工作占用，只剩半天机时，研究者沿用已记录的逐条计时方案。"
        "再问：研究者说过自己偏爱小规模实验吗？把资源条件和选择一起保存，切回科研时才查得到当时的理由。"
        "提出对照设想，不宣称已经验证。")


def main():
    with zipfile.ZipFile(SRC) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    srels = etree.fromstring(data["ppt/slides/_rels/slide15.xml.rels"])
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
                    for extra in runs[1:]:
                        first.remove(extra)
                    runs[0].find(f"{{{A}}}t").text = TEXT
                    done = True
            data[npath] = etree.tostring(nroot, xml_declaration=True, encoding="UTF-8", standalone=True)
    if not done:
        raise SystemExit("slide15 notes body not found")
    with zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            zout.writestr(n, data[n])
    print("slide15 notes aligned ->", DST)


if __name__ == "__main__":
    main()
