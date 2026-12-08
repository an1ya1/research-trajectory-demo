# -*- coding: utf-8 -*-
"""Remove the backup slide (original page 20) from the deck copy and sync slide-16 notes.

Only p:sldIdLst entry for the target slide is removed; relationships, content-type
registration and orphan parts are left to clean_orphans.py afterwards.
"""
import sys
import zipfile
from pathlib import Path

from lxml import etree

SRC = Path(sys.argv[1])
DST = Path(sys.argv[2])

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}

NEW_NOTES = (
    "把三行读成三个已验证的机制：写入必须有原话依据；旧前提要显式退役；"
    "模型间比较只认外部裁判。第三行举旧裁判幻觉放行的活例，说明自评反转不是纸面结论。"
    "三处数据都可在组内归档复核：v4 收口运行、Kimi v1/v4 复评报告。"
)


def main():
    with zipfile.ZipFile(SRC) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}

    pres = etree.fromstring(data["ppt/presentation.xml"])
    rels = etree.fromstring(data["ppt/_rels/presentation.xml.rels"])
    rid_to_target = {rel.get("Id"): rel.get("Target") for rel in rels}

    sld_id_lst = pres.find("p:sldIdLst", NS)
    entries = sld_id_lst.findall("p:sldId", NS)
    if len(entries) != 20:
        raise SystemExit(f"expected 20 slides, found {len(entries)}")
    last = entries[-1]
    rid = last.get(f"{{{NS['r']}}}id")
    target = rid_to_target[rid]
    if not target.endswith("slide20.xml"):
        raise SystemExit(f"last slide maps to {target}, not slide20.xml; abort")
    sld_id_lst.remove(last)

    # Drop the presentation-level relationship to the removed slide.
    for rel in list(rels):
        if rel.get("Id") == rid:
            rels.remove(rel)

    data["ppt/presentation.xml"] = etree.tostring(pres, xml_declaration=True, encoding="UTF-8", standalone=True)
    data["ppt/_rels/presentation.xml.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    # Remove the slide part, its rels and its notes part if present.
    slide_part = "ppt/" + target.lstrip("/") if not target.startswith("ppt/") else target
    slide_part = "ppt/slides/slide20.xml"
    slide_rels = "ppt/slides/_rels/slide20.xml.rels"
    notes_part = None
    if slide_rels in data:
        srels = etree.fromstring(data[slide_rels])
        for rel in srels:
            if rel.get("Type", "").endswith("/notesSlide"):
                t = rel.get("Target").replace("../", "ppt/")
                notes_part = t
    for part in (slide_part, slide_rels, notes_part):
        if part and part in data:
            del data[part]
            ct_name = "/" + part
            ct = etree.fromstring(data["[Content_Types].xml"])
            for ov in list(ct):
                if ov.get("PartName") == ct_name:
                    ct.remove(ov)
            data["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone=True)
    if notes_part and notes_part + ".rels" in data:
        del data[notes_part + ".rels"]
    if notes_part:
        nrels_path = "ppt/notesSlides/_rels/" + notes_part.split("/")[-1] + ".rels"
        if nrels_path in data:
            del data[nrels_path]

    # Sync slide-16 speaker notes body to the rewritten inspiration content.
    notes16_rels = "ppt/slides/_rels/slide16.xml.rels"
    if notes16_rels in data:
        srels = etree.fromstring(data[notes16_rels])
        for rel in srels:
            if rel.get("Type", "").endswith("/notesSlide"):
                npath = rel.get("Target").replace("../", "ppt/")
                if npath in data:
                    nroot = etree.fromstring(data[npath])
                    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
                    bodies = nroot.findall(f".//{{{NS['p']}}}sp")
                    for sp in bodies:
                        ph = sp.find(f".//{{{NS['p']}}}ph")
                        if ph is not None and ph.get("type") == "body":
                            tx = sp.find(f"{{{NS['p']}}}txBody")
                            paras = tx.findall(f"{{{a}}}p")
                            first = paras[0]
                            for extra in paras[1:]:
                                tx.remove(extra)
                            runs = first.findall(f"{{{a}}}r")
                            if runs:
                                keep = runs[0]
                                for extra in runs[1:]:
                                    first.remove(extra)
                                t = keep.find(f"{{{a}}}t")
                                t.text = NEW_NOTES
                            else:
                                r = etree.SubElement(first, f"{{{a}}}r")
                                t = etree.SubElement(r, f"{{{a}}}t")
                                t.text = NEW_NOTES
                    data[npath] = etree.tostring(nroot, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            if n in data:
                zout.writestr(n, data[n])
    print("removed slide20 and synced slide16 notes ->", DST)


if __name__ == "__main__":
    main()
