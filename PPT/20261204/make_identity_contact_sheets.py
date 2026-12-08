from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

root = Path(r"D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\identity-wiki-group-meeting-screenshots")
files = sorted(root.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[-1]))
font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 20)
for batch_idx in range(3):
    batch = files[batch_idx * 10:(batch_idx + 1) * 10]
    thumb_w, thumb_h = 480, 270
    label_h, gap = 34, 16
    cols = 2
    rows = (len(batch) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w + (cols + 1) * gap, rows * (thumb_h + label_h) + (rows + 1) * gap), "#DDD8CC")
    draw = ImageDraw.Draw(sheet)
    for i, file in enumerate(batch):
        page_no = int(file.stem.split("-")[-1])
        image = Image.open(file).convert("RGB").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        x = gap + (i % cols) * (thumb_w + gap)
        y = gap + (i // cols) * (thumb_h + label_h + gap)
        sheet.paste(image, (x, y))
        draw.text((x + 6, y + thumb_h + 4), f"第 {page_no} 页", font=font, fill="#18201F")
    out = root / f"contact-{batch_idx + 1}.jpg"
    sheet.save(out, quality=88, optimize=True)
    print(out, out.stat().st_size)
