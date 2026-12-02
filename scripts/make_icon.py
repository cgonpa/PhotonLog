"""Draw the PhotonLog taskbar icon (assets/photonlog.ico) in the page's own palette.

Run with the project venv:  .venv\\Scripts\\python.exe scripts\\make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

NIGHT = (26, 30, 31)
DEEP = (46, 52, 53)
STAR = (232, 228, 220)
GOLD = (178, 145, 79)
WARM = (196, 123, 116)

S = 1024  # drawn large, then scaled down for clean edges
OUT = Path(__file__).resolve().parent.parent / "assets" / "photonlog.ico"


def star_points(cx, cy, long_r, waist_r, n=4, rot=-math.pi / 2):
    pts = []
    for i in range(n * 2):
        r = long_r if i % 2 == 0 else waist_r
        a = rot + i * math.pi / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def glow(size, draw_fn, radius, colour, strength=1.0):
    layer = Image.new("L", size, 0)
    draw_fn(ImageDraw.Draw(layer))
    layer = layer.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, int(v * strength)))
    tinted = Image.new("RGBA", size, colour + (0,))
    tinted.putalpha(layer)
    return tinted


def build():
    c = S / 2
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Rounded-square body with a soft lighter centre.
    body = Image.new("RGBA", (S, S), NIGHT + (255,))
    centre = Image.new("RGBA", (S, S), DEEP + (0,))
    centre.putalpha(Image.radial_gradient("L").resize((S, S)).point(lambda v: 255 - v))
    body = Image.alpha_composite(body, centre)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=210, fill=255)
    img.paste(body, (0, 0), mask)

    # Faint orbit ring, tilted, as a nod to the astro side.
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((c - 380, c - 380, c + 380, c + 380), outline=GOLD + (150,), width=14)
    ring = ring.resize((S, int(S * 0.42)), Image.LANCZOS)
    ring = ring.rotate(-28, resample=Image.BICUBIC, expand=False)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    canvas.paste(ring, (0, int((S - ring.height) / 2)))
    canvas = ImageChops.multiply(canvas, Image.merge("RGBA", (mask, mask, mask, mask)))
    img = Image.alpha_composite(img, canvas)

    # Warm halo, then the four-point star.
    img = Image.alpha_composite(
        img, glow((S, S), lambda d: d.ellipse((c - 250, c - 250, c + 250, c + 250), fill=255), 110, WARM, 0.75)
    )
    img = Image.alpha_composite(
        img, glow((S, S), lambda d: d.polygon(star_points(c, c, 400, 62), fill=255), 28, GOLD, 1.2)
    )
    d = ImageDraw.Draw(img)
    d.polygon(star_points(c, c, 380, 56), fill=STAR + (255,))
    d.polygon(star_points(c, c, 150, 44, rot=-math.pi / 4), fill=STAR + (255,))  # small diagonal flare
    d.ellipse((c - 62, c - 62, c + 62, c + 62), fill=(255, 250, 240, 255))
    return img


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    build().save(OUT, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
    print("wrote", OUT)
