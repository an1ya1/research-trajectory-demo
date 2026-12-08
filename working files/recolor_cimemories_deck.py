from pathlib import Path

root = Path(r"D:\research-trajectory-demo\research-trajectory-demo\working files\decks\identity-wiki-group-meeting-ff7b2656")
replacements = {
    "#F7F3E8": "#F7F7F5",
    "#18201F": "#181818",
    "#214F4B": "#242424",
    "#C46B4B": "#6B6B6B",
    "#68716C": "#6B6B6B",
    "#D8D4CA": "#D7D7D3",
    "#E9E3D6": "#EAEAE7",
    "#DCE5DF": "#E7E7E4",
    "#F0DDD2": "#E1E1DE",
    "#1F2937": "#262626",
    "#4472C4": "#404040",
    "#ED7D31": "#808080",
    "#FFC000": "#909090",
    "#5B9BD5": "#606060",
    "#70AD47": "#707070",
    "#0563C1": "#404040",
    "#954F72": "#606060",
}
paths = [root / "identity-wiki-group-meeting.pptd"]
paths.extend(root / "pages" / f"page-{number}.page" for number in range(18, 33))
for path in paths:
    text = path.read_text(encoding="utf-8")
    for old, new in replacements.items():
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    print(f"已统一黑白灰配色：{path.name}")
