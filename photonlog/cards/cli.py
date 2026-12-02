"""Command line: python -m photonlog cards render sessions/x.yaml [-o out.png] [--html]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .session import load_session


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # degree signs and primes on Windows consoles

    parser = argparse.ArgumentParser(prog="python -m photonlog cards", description="Instagram data cards for Seestar sessions")
    sub = parser.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("render", help="render the object data card for a session file")
    r.add_argument("session", type=Path, help="session YAML")
    r.add_argument("-o", "--output", type=Path, default=None, help="PNG path (default: output/<date>_<object>.png)")
    r.add_argument("--html", action="store_true", help="also keep the rendered HTML next to the PNG")
    r.add_argument("--online", action="store_true", help="fall back to Simbad for unknown objects (needs astroquery)")
    r.add_argument("--design", choices=["classic", "glass"], default="classic",
                   help="classic = option 1, the technical cards (default); glass = option 3, frosted panels "
                        "over your own photo")
    r.add_argument("--card", default=None,
                   choices=["object", "light", "ladder", "galaxy", "galaxy3d", "milkyway",
                            "glass_cover", "glass_starless", "glass_session", "glass_galaxy", "glass_galaxy3d",
                            "glass_milkyway", "both", "all"],
                   help="classic: object = data card over the photo, light = when that light left, ladder = distance "
                        "ladder (standalone), galaxy = galactic position (top-down), galaxy3d = galactic position "
                        "(oblique, with height), milkyway = the Milky Way to scale; both = object+light. "
                        "glass: glass_cover = your photo with the name and key facts on one panel along the bottom, "
                        "glass_session = the night (altitude chart and sky dome) and how it was captured, glass_galaxy / "
                        "glass_galaxy3d / glass_milkyway = the galactic cards of option 1 on glass; both = cover+session. "
                        "all = every card of the chosen design. "
                        "Default: object (classic) or all (glass)")
    r.add_argument("--ladder", choices=["merged", "separate", "off"], default=None,
                   help="where the distance ladder goes (overrides the session file): merged into the light card, "
                        "its own card, or off")
    r.add_argument("--highres", action="store_true",
                   help="also render a higher-resolution copy (same layout at 3x pixel density, e.g. "
                        "3240x4050) for printing or close inspection, named '..._highres.png'")
    r.add_argument("--lang", choices=["en", "es", "both"], default="en",
                   help="card language: en, es, or both (renders each card twice, Spanish files get "
                        "an '_es' suffix). Spanish uses session light_text_es/description_es if given, "
                        "otherwise a translated version of the computed text.")

    o = sub.add_parser("objects", help="list the objects in the local catalog")
    o.add_argument("query", nargs="?", default="", help="filter text")

    s = sub.add_parser("sky", help="render the On the sky card (the Universe view's) of a processed image")
    s.add_argument("target", help="the target's key, as in the page (e.g. M13, NGC7331)")
    s.add_argument("image", help="the processed image's file name (e.g. M13_406f_v1.jpg)")
    s.add_argument("--lang", choices=["en", "es", "both"], default="en")
    s.add_argument("--highres", action="store_true", help="also a copy at 3x pixel density")

    args = parser.parse_args(argv)

    if args.cmd == "sky":
        from ..library.scan import norm
        from ..web.server import temporary_server
        from .post import PostError, render_sky
        try:
            with temporary_server() as base_url:
                for png in render_sky(norm(args.target), args.image, ["en", "es"] if args.lang == "both" else [args.lang],
                                      args.highres, base_url, log=lambda m: None):
                    print(png)
        except PostError as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    if args.cmd == "objects":
        from ..core.catalog import Catalog
        q = args.query.lower()
        for obj in Catalog().objects:
            line = f"{obj.id:10s} {obj.common_name:28s} {obj.type:34s} {obj.constellation}"
            if q in line.lower():
                print(line)
        return 0

    if args.cmd == "render":
        from .config import HIGH_RES_SCALE
        from .render import CARDS, cards_for, render_card
        session = load_session(args.session)
        if args.online:
            session.online = True
        if args.ladder:
            session.ladder = args.ladder
        selection = args.card or ("object" if args.design == "classic" else "all")
        cards = cards_for(session, selection, args.design)
        scales = [1, HIGH_RES_SCALE] if args.highres else [1]
        langs = ["en", "es"] if args.lang == "both" else [args.lang]
        for card in cards:
            for lang in langs:
                for scale in scales:
                    out = args.output
                    if out and (len(cards) > 1 and card != "object" or scale != 1 or len(langs) > 1):
                        suffix = (CARDS[card][2] if len(cards) > 1 and card != "object" else "") + \
                                  ("_es" if lang == "es" and len(langs) > 1 else "") + \
                                  ("_highres" if scale != 1 else "")
                        out = out.with_name(out.stem + suffix + out.suffix)
                    try:
                        res = render_card(session, card, out, keep_html=args.html, scale=scale, lang=lang)
                    except ValueError as e:
                        print(f"card     {card}\nskipped  {e}")
                        continue
                    print(f"card     {card}" + (f" ({scale}x)" if scale != 1 else "") + f" [{lang}]")
                    print(f"object   {res.obj.id} · {res.obj.common_name}  ({res.obj.ra_hms} {res.obj.dec_dms})")
                    if res.track is not None:
                        t = res.track
                        print(f"photo    {res.photo_path}")
                        print(f"night    max alt {t.max_alt:.1f}° at {t.max_time:%H:%M}, "
                              f"capture {t.capture_time:%H:%M} at {t.capture_alt:.1f}°, moon {t.moon_illum*100:.0f}%")
                        if res.contrast is not None:
                            print(f"contrast {res.contrast.describe()}")
                    if res.milestones:
                        print("light    " + " | ".join(f"{m.when()} {m.label}" for m in res.milestones))
                    if res.anchors:
                        print("ladder   " + " | ".join(a.name for a in res.anchors))
                    if res.summary:
                        print(f"summary  {res.summary}")
                    elif res.position:
                        p = res.position
                        print(f"galactic l {p.l_deg:.2f}° b {p.b_deg:.2f}° · {p.r_gc_ly:,.0f} ly from the GC · {p.z_label}")
                    for n in res.notes:
                        print(f"note     {n}")
                    print(f"png      {res.png_path}" + (f"\nhtml     {res.html_path}" if res.html_path else ""))
        return 0
    return 1
