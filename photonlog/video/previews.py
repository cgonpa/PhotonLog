"""The short clips the Video tab plays when the mouse rests on a choice: one draft per choice, made once from one
image (the Pleiades: a starless copy, an asteroid in its subs, an open cluster for the time machine), then a few
seconds of it cut, and cropped to the part that changes where that is only a part.

    .venv\\Scripts\\python.exe -m photonlog.video.previews          # render what's missing, then cut every clip
    .venv\\Scripts\\python.exe -m photonlog.video.previews --cut    # only cut again (after changing CLIPS)

The drafts are kept in output/previews/ (made with save=False, so the image's own videos and tour stay as they
were); the clips go to web/static/previews/<row>-<value>.mp4, which the page asks for.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from ..cards import post
from ..core.paths import OUTPUT_DIR
from .make import _ffmpeg_config, find_ffmpeg, render_video

SRC_DIR = OUTPUT_DIR / "previews"
CLIP_DIR = Path(__file__).resolve().parents[1] / "web" / "static" / "previews"
WITH_STARLESS = ("m45", "M45_Pleiades_487f_v2.jpg")
NO_STARLESS = ("m45", "M45_Pleiades_203f_v1.jpg")     # the slow zooms only show without a starless copy
FPS = 30

# draft name -> (image, the render's choices); the rest at their defaults
DRAFTS = {
    "pullback": (WITH_STARLESS, {"opening": "pullback"}),
    "dive": (WITH_STARLESS, {"opening": "dive"}),
    "zoomin": (NO_STARLESS, {"opening": "zoomin"}),
    "zoomout": (NO_STARLESS, {"opening": "zoomout"}),
    "fly": (WITH_STARLESS, {"opening": "fly"}),
    "flyorbit": (WITH_STARLESS, {"opening": "fly", "orbit": True}),
    "flyout": (WITH_STARLESS, {"opening": "flyout"}),
    "hr": (WITH_STARLESS, {"opening": "hr", "style": "clean"}),
    "hrcard": (WITH_STARLESS, {"opening": "hr", "style": "card"}),
    "hrdots": (WITH_STARLESS, {"opening": "hr", "style": "clean", "hrstars": "dots"}),
    "hr3dhist": (WITH_STARLESS, {"opening": "hr", "style": "clean", "hr3d": "hist"}),
    "hr3doff": (WITH_STARLESS, {"opening": "hr", "style": "clean", "hr3d": "off"}),
    "time": (WITH_STARLESS, {"opening": "time"}),
    "timemarks": (WITH_STARLESS, {"opening": "time", "tmclean": False}),
    "asteroid": (WITH_STARLESS, {"opening": "asteroid"}),
    "stack": (WITH_STARLESS, {"opening": "stack"}),
    "orbit": (WITH_STARLESS, {"opening": "orbit"}),
}

DEFAULTS = {"stars": "keep", "end": 0, "style": "clean", "hrstars": "real", "speed": 1.0, "tmclean": True, "solar": True,
            "orbit": False, "hr3d": "window", "res": 1080}

# clip (<row>-<value>, as the page names its buttons) -> (draft, from s, seconds of it, played how many times as fast,
# crop (x, y, w, h) as parts of the frame, or None for all of it). A tour or story: the whole of it, played fast;
# a choice inside one: the part where it shows, cropped to it. speed-<opening>: a stretch at its own pace, which the
# page plays at the pace the mouse rests on.
PHOTO = (0.0, 0.42, 1.0, 0.45)            # the HR video's photo, under its panels
LEFT_PANELS = (0.02, 0.135, 0.46, 0.285)  # the HR video's histogram and, under it, its 3D window
LOWER = (0.0, 0.3, 1.0, 0.6)              # the time machine's field below the name, where the tails run longest
CLIPS: dict[str, tuple[str, float, float, float, tuple[float, float, float, float] | None]] = {
    "opening-pullback": ("pullback", 0, 11.5, 2, None),
    "opening-dive": ("dive", 0, 12, 2, None),
    "opening-zoomin": ("zoomin", 0, 18, 3, None),
    "opening-zoomout": ("zoomout", 0, 19, 3, None),
    "opening-fly": ("fly", 0, 19, 3, None),
    "opening-flyout": ("flyout", 0, 19, 3, None),
    "orbit-name": ("fly", 10, 9, 1.5, None),
    "orbit-orbit": ("flyorbit", 17, 20, 3, None),
    "opening-hr": ("hr", 2, 36, 6, None),
    "style-clean": ("hr", 2, 36, 6, None),
    "style-card": ("hrcard", 2, 18, 3, None),
    "hrstars-real": ("hr", 10, 14, 2, PHOTO),
    "hrstars-dots": ("hrdots", 10, 14, 2, PHOTO),
    "hr3d-window": ("hr", 7, 12, 2, LEFT_PANELS),
    "hr3d-hist": ("hr3dhist", 7, 12, 2, LEFT_PANELS),
    "hr3d-off": ("hr3doff", 7, 12, 2, LEFT_PANELS),
    "opening-time": ("time", 0, 35, 6, None),
    "tmclean-clean": ("time", 8, 9, 1.5, LOWER),
    "tmclean-marks": ("timemarks", 8, 9, 1.5, LOWER),
    "opening-asteroid": ("asteroid", 0, 23.5, 4, None),
    "opening-stack": ("stack", 2, 18, 3, None),
    "opening-orbit": ("orbit", 0, 22, 3.5, None),
    "speed-time": ("time", 6, 6, 1, None),
    "speed-stack": ("stack", 4, 6, 1, None),
    "speed-orbit": ("orbit", 6, 6, 1, None),
    "speed-asteroid": ("asteroid", 6, 6, 1, None),
    "speed-fly": ("fly", 4, 6, 1, None),
    "speed-flyout": ("flyout", 4, 6, 1, None),
    "speed-hr": ("hr", 10, 6, 1, None),
}


def render_drafts(only: list[str] | None = None, log=print) -> None:
    """Each draft not made yet, into SRC_DIR; the image's own folder and saved tour untouched."""
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    keep = post.POST_DIR
    post.POST_DIR = SRC_DIR / "_render"
    try:
        for name, ((key, file), choices) in DRAFTS.items():
            out = SRC_DIR / f"{name}.mp4"
            if (only and name not in only) or (not only and out.exists()):
                continue
            t0 = time.time()
            log(f"{name}: rendering")
            made = render_video(key, file, None, "reel", "en", True, FPS, save=False, log=lambda *_: None,
                                **{**DEFAULTS, **choices})
            made["video"].replace(out)
            log(f"{name}: {made['seconds']:.1f} s of video in {time.time() - t0:.0f} s")
    finally:
        post.POST_DIR = keep


def cut(log=print) -> None:
    """Every clip in CLIPS from its draft: muted, small, looping cleanly enough to play on hover."""
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    for name, (draft, start, secs, fast, crop) in CLIPS.items():
        if not (SRC_DIR / f"{draft}.mp4").exists():
            log(f"{name}: no {draft} draft yet")
            continue
        vf = [f"crop=iw*{crop[2]}:ih*{crop[3]}:iw*{crop[0]}:ih*{crop[1]}"] if crop else []
        vf += [f"setpts=PTS/{fast}", "scale=360:-2", "fps=30"]
        out = CLIP_DIR / f"{name}.mp4"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{start}", "-t", f"{secs}",
                        "-i", str(SRC_DIR / f"{draft}.mp4"), "-vf", ",".join(vf), "-an", "-c:v", "libx264",
                        "-preset", "slow", "-crf", "30", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                       check=True)
        log(f"{out.name}: {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--cut" not in args:
        render_drafts([a for a in args if not a.startswith("--")] or None)
    cut()
