"""python -m photonlog video TARGET IMAGE — a tour video of a plate-solved image (see docs/cards.md)."""

from __future__ import annotations

import argparse
import sys
import time

from ..cards.post import PostError
from ..library.scan import norm
from .encode import VideoError
from .make import BOTH, FORMATS, FPS, FPS_CHOICES, OPENINGS, RESOLUTIONS, render_video
from .tour import STARS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m photonlog video",
        description="A tour of a plate-solved image: from its target out to the whole photo, then to each "
                    "object picked in the Cards panel's Video tab (sessions/<image>.yaml), and back.")
    ap.add_argument("target", help="the target's key, as in the page (e.g. M13, NGC7331)")
    ap.add_argument("image", help="the processed image's file name (e.g. M13_312f_v2.jpg)")
    ap.add_argument("--format", choices=[*FORMATS, "both"], default="reel", help="reel 1080×1920, feed34 1080×1440 (3:4), feed 1080×1350 (4:5); both: reel and feed34")
    ap.add_argument("--lang", choices=["en", "es", "both"], default="en")
    ap.add_argument("--draft", action="store_true", help="half size and quick, to check the path")
    ap.add_argument("--fps", type=int, choices=list(FPS_CHOICES), help=f"(default: the saved one's, else {FPS})")
    ap.add_argument("--opening", choices=OPENINGS, help="pullback: close on the target, out to the whole photo; "
                    "dive: from the whole photo into the target (default: the saved tour's, else pullback); "
                    "zoomin / zoomout: no tour, one slow zoom into the target or out of it, ending on its name; "
                    "fly: the zoom in, in 3D, each star at its Gaia distance (needs <image>_starless.jpg); "
                    "flyout: the same flight backwards, a histogram of the stars' distances filling along the bottom; "
                    "hr: no tour, the photo's stars filling the HR diagram, the nearest first")
    ap.add_argument("--stars", choices=STARS, help="a slow zoom's stars, with <image>_starless.jpg beside the image: "
                    "keep, fade (out) or back (out and back in) (default: the saved one's, else keep)")
    ap.add_argument("--res", type=int, choices=RESOLUTIONS, help="the width: 1080 or 1440 (default: the saved "
                    "tour's, else 1080)")
    args = ap.parse_args(argv)

    fmts = list(BOTH) if args.format == "both" else [args.format]
    langs = ["en", "es"] if args.lang == "both" else [args.lang]
    last = [0.0]

    def progress(done, total):
        if time.time() - last[0] > 2 or done == total:
            last[0] = time.time()
            print(f"  frame {done}/{total}", flush=True)

    try:
        for fmt in fmts:
            for lang in langs:
                out = render_video(norm(args.target), args.image, None, fmt, lang, args.draft, args.fps, progress,
                                   save=False, opening=args.opening, res=args.res, stars=args.stars)
                print(out["video"])
    except (VideoError, PostError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0
