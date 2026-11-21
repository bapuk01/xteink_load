"""Generate assets/app.ico (run once; the .ico is committed)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 1024  # draw large, then downscale for smooth edges
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

d.rounded_rectangle((40, 40, S - 40, S - 40), radius=200, fill=(31, 78, 140, 255))

# page with a folded corner
px0, py0, px1, py1 = 250, 150, 774, 820
fold = 150
d.polygon([(px0, py0), (px1 - fold, py0), (px1, py0 + fold), (px1, py1), (px0, py1)], fill=(255, 255, 255, 255))
d.polygon([(px1 - fold, py0), (px1, py0 + fold), (px1 - fold, py0 + fold)], fill=(196, 214, 238, 255))

# text lines
for i, w in enumerate((420, 420, 420, 300)):
    y = py0 + 230 + i * 78
    d.rounded_rectangle((px0 + 52, y, px0 + 52 + w, y + 34), radius=17, fill=(150, 170, 200, 255))

# EPUB tag
d.rounded_rectangle((px0 - 40, 690, px1 + 40, 900), radius=60, fill=(242, 140, 40, 255))
font = None
for name in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
    try:
        font = ImageFont.truetype(name, 150)
        break
    except OSError:
        continue
if font:
    d.text(((px0 + px1) // 2, 795), "EPUB", font=font, fill=(255, 255, 255, 255), anchor="mm")

out = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
out.parent.mkdir(exist_ok=True)
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save(out.with_suffix(".png"))
print("written", out)
