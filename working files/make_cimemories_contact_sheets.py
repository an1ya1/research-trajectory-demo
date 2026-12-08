from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

root = Path(r"D:\research-trajectory-demo\research-trajectory-demo\PPT\20261204\cimemories-after-screenshots")
thumb_w, thumb_h = 480, 270
label_h = 28
font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 16)
for sheet_index in range(4):
    canvas = Image.new("RGB", (thumb_w * 3, (thumb_h + label_h) * 3), "#D0D0D0")
    draw = ImageDraw.Draw(canvas)
    for cell in range(9):
        number = sheet_index * 9 + cell + 1
        if number > 33:
            break
        image = Image.open(root / f"page-{number}.png").convert("RGB")
        image.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        x = (cell % 3) * thumb_w
        y = (cell // 3) * (thumb_h + label_h)
        canvas.paste(image, (x, y))
        draw.rectangle((x, y + thumb_h, x + thumb_w, y + thumb_h + label_h), fill="#202020")
        draw.text((x + 10, y + thumb_h + 4), f"PAGE {number:02d}", font=font, fill="#FFFFFF")
    target = root / f"contact-{sheet_index + 1}.jpg"
    canvas.save(target, quality=88)
    print(target)
