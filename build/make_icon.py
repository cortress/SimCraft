"""Erzeugt das App-Icon (dunkle Kachel, gruenes Tetraeder-Netz)."""
import sys
from PIL import Image, ImageDraw, ImageFilter

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=(24, 25, 28, 255),
                    outline=(255, 255, 255, 40), width=8)
P = {"a": (512, 190), "b": (230, 720), "c": (800, 760), "d": (600, 520)}
edges = [("a", "b"), ("a", "c"), ("b", "c"), ("a", "d"), ("b", "d"), ("c", "d")]
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
g = ImageDraw.Draw(glow)
for u, v in edges:
    g.line([P[u], P[v]], fill=(89, 178, 51, 200), width=60)
glow = glow.filter(ImageFilter.GaussianBlur(40))
img = Image.alpha_composite(img, glow)
d = ImageDraw.Draw(img)
for u, v in edges:
    d.line([P[u], P[v]], fill=(140, 230, 100, 255) if "d" not in (u, v) else (89, 178, 51, 255), width=34)
for p in P.values():
    d.ellipse([p[0] - 34, p[1] - 34, p[0] + 34, p[1] + 34], fill=(255, 255, 255, 255))
img.save(sys.argv[1], sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save(sys.argv[1].replace(".ico", ".png"))
