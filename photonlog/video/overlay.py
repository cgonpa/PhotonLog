"""The tour's name tags (in the glass cards' style) and end title (only its words), drawn once by Chromium and cut
into sprites that frames.frost lays over the moving photo."""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

from ..cards.config import GLASS_DESIGN
from .frames import sprite_from_png

TEMPLATES = Path(__file__).resolve().parent / "templates"
MARGIN = 40          # CSS px round each panel, for its shadow
TAG_RADIUS, TAG_BLUR = 26, 14      # the tags' glass (the end title has none: only its words)


def make_sprites(tags: list[dict], title: dict, fonts: dict, accent: str, tint: float, lang: str,
                 width: int, caption: dict | None = None, right: int = 0) -> dict:
    """tags: [{key, name, line, icon, main}]; title: {kicker, name, line, by_left, by_right, handle}; caption: a
    slow zoom's name at its end, {kicker, name, line}; right: px the title keeps clear of on the right (a Reel's
    buttons). Laid out for a 1080 px wide video and shot at width/1080.
    Returns {key: sprite, "~title": sprite, "~name": sprite (with a caption)}."""
    from playwright.sync_api import sync_playwright

    scale = width / 1080
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("sprites.html.j2").render(
        tags=tags, fonts=fonts, accent=accent, tint=tint, lang=lang, g=GLASS_DESIGN, W=1080, m=MARGIN,
        inset=GLASS_DESIGN["inset"], right=right, caption=caption, **title)
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        page_path = Path(tmp) / "sprites.html"
        page_path.write_text(html, encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=scale)
            page.goto(page_path.as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(120)
            for box in page.query_selector_all(".box"):
                key = box.get_attribute("data-key")
                b = box.bounding_box()
                panel = box.query_selector(".tag, .title").bounding_box()
                png = box.screenshot(omit_background=True, animations="disabled")
                img = Image.open(io.BytesIO(png))
                sx, sy = img.width / b["width"], img.height / b["height"]
                rect = (round((panel["x"] - b["x"]) * sx), round((panel["y"] - b["y"]) * sy),
                        round((panel["x"] - b["x"] + panel["width"]) * sx) - 1,
                        round((panel["y"] - b["y"] + panel["height"]) * sy) - 1)
                title = key in ("~title", "~name")
                out[key] = sprite_from_png(img, rect, TAG_RADIUS * scale, TAG_BLUR * scale, plain=title)
            browser.close()
    return out
