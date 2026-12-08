# -*- coding: utf-8 -*-
"""Sync slide-16 speaker notes to the identity-switch framing."""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

NEW_NOTES = (
    "把三行读成身份切换记忆的三个防线：写入时不许编造跨域属性；切换后该穿透的资源约束要穿透、"
    "该隔离的业务细节要隔离；衡量混淆率只认外部裁判，不问模型自己。第二行点出不对称隔离是我们的核心主张，"
    "第三行用旧裁判幻觉放行的活例说明自评反转不是纸面结论。数据可在组内三场景盲测、2×2 归因与 Kimi 复评归档复核。"
)


def main():
    with zipfile.ZipFile(SRC) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    rels_path = "ppt/slides/_rels/slide16.xml.rels"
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
                        runs[0].find(f"{{{A}}}t").text = NEW_NOTES
                    else:
                        r = etree.SubElement(first, f"{{{A}}}r")
                        etree.SubElement(r, f"{{{A}}}t").text = NEW_NOTES
                    done = True
            data[npath] = etree.tostring(nroot, xml_declaration=True, encoding="UTF-8", standalone=True)
    if not done:
        raise SystemExit("slide16 notes body not found")
    with zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            zout.writestr(n, data[n])
    print("notes synced ->", DST)


if __name__ == "__main__":
    main()
