from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

root = Path(r"D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\identity-wiki-expanded-screenshots")
page_numbers = [2, 10] + list(range(16, 34))
files = [root / f"page-{n}.png" for n in page_numbers]
font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 20)
for batch_idx in range(4):
    batch = files[batch_idx * 5:(batch_idx + 1) * 5]
    thumb_w, thumb_h = 640, 360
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
    out = root / f"expanded-contact-{batch_idx + 1}.jpg"
    sheet.save(out, quality=90, optimize=True)
    print(out, out.stat().st_size)
