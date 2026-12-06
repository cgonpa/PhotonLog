"""ffmpeg: raw frames in through a pipe, an H.264 MP4 that plays on a phone out."""

from __future__ import annotations

import functools
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# how to get ffmpeg, said when it isn't found
_INSTALL = {"win32": "`winget install ffmpeg`", "darwin": "`brew install ffmpeg`"}.get(sys.platform, "`sudo apt install ffmpeg`")


class VideoError(RuntimeError):
    """Something the page should say in plain words."""


def find_ffmpeg(configured: str | None = None) -> Path:
    for c in (configured, shutil.which("ffmpeg")):
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    raise VideoError(f"ffmpeg not found. Install it (ffmpeg.org, or {_INSTALL}) "
                     "or set ffmpeg in config/library.yaml.")


@functools.cache
def has_nvenc(ffmpeg: Path) -> bool:
    """True when ffmpeg can encode on an NVIDIA card: tried once on a tiny clip, since a build can list
    h264_nvenc and still fail without the card or its driver."""
    try:
        return subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                               "-i", "color=s=256x256:d=0.1", "-c:v", "h264_nvenc", "-f", "null", "-"],
                              capture_output=True, timeout=20, creationflags=_NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _codec(ffmpeg: Path, draft: bool) -> list[str]:
    """The NVIDIA card's encoder when there is one (a tour encodes ~40% faster: the CPU is left to draw the
    frames), else x264. Same picture either way; NVENC's file is about twice the size."""
    # a final video is capped at 20 Mbps: Instagram re-encodes to a few Mbps anyway and its own ceiling is 25,
    # so the quality setting stays in charge and only the rare busy frame is held back
    cap = [] if draft else ["-maxrate", "20M", "-bufsize", "40M"]
    if has_nvenc(ffmpeg):
        return ["-c:v", "h264_nvenc", "-preset", "p4" if draft else "p7", "-tune", "hq",
                "-rc", "vbr", "-cq", "25" if draft else "19", "-b:v", "0", *cap]
    return ["-c:v", "libx264", "-preset", "veryfast" if draft else "slow", "-crf", "23" if draft else "17", *cap]


IG_MAX_MBPS = 25          # Instagram's ceiling for an upload's bitrate (it re-encodes anything to a few Mbps)
_probed: dict[tuple[str, float], dict | None] = {}


def probe(ffmpeg: Path, video: Path) -> dict | None:
    """What a finished MP4 really is, read with ffprobe (beside ffmpeg): {w, h, fps, seconds, mbps, mb, encoder}.
    Kept per file and time it was written, so a page that lists the videos asks once. None without ffprobe."""
    key = (str(video), video.stat().st_mtime)
    if key in _probed:
        return _probed[key]
    exe = ffmpeg.with_name("ffprobe" + ffmpeg.suffix)
    exe = exe if exe.is_file() else (Path(p) if (p := shutil.which("ffprobe")) else None)
    out = None
    if exe:
        try:
            import json
            r = subprocess.run([str(exe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,avg_frame_rate:stream_tags=encoder:format=duration,size,bit_rate",
                                "-of", "json", str(video)], capture_output=True, timeout=20, creationflags=_NO_WINDOW)
            j = json.loads(r.stdout or b"{}")
            s, f = (j.get("streams") or [{}])[0], j.get("format") or {}
            n, d = (s.get("avg_frame_rate") or "0/1").split("/")
            enc = (s.get("tags") or {}).get("encoder", "")
            out = {"w": s.get("width"), "h": s.get("height"), "fps": round(int(n) / int(d)) if int(d) else None,
                   "seconds": round(float(f.get("duration", 0)), 1), "mbps": round(int(f.get("bit_rate", 0)) / 1e6, 1),
                   "mb": round(int(f.get("size", 0)) / 1e6),
                   "encoder": "NVENC" if "nvenc" in enc else "x264" if "264" in enc else enc.split(" ")[-1] or None}
        except (OSError, subprocess.SubprocessError, ValueError, ZeroDivisionError):
            out = None
    _probed[key] = out
    return out


def info_line(p: dict | None, speed: str | None = None, made: float | None = None) -> str:
    """A video's facts in one line, as the PC's player and the phone's show them under it:
    1080×1920 · 60 fps · 32.4 s · 14.1 Mbps ✓ IG · 57 MB · 0.75× · NVENC · made 7 Nov 21:14."""
    import time
    bits = []
    if p:
        if p.get("w") and p.get("h"):
            bits.append(f"{p['w']}×{p['h']}")
        if p.get("fps"):
            bits.append(f"{p['fps']} fps")
        if p.get("seconds"):
            bits.append(f"{p['seconds']:g} s")
        if p.get("mbps"):
            # only a 1080 wide video goes to Instagram; a 1440 one is a copy to keep, no verdict on it
            ig = "" if (p.get("w") or 0) > 1080 else " ✓ IG" if p["mbps"] <= IG_MAX_MBPS else f" ⚠ over IG’s {IG_MAX_MBPS}"
            bits.append(f"{p['mbps']:g} Mbps{ig}")
        if p.get("mb"):
            bits.append(f"{p['mb']} MB")
    if speed:
        bits.append(speed.replace("x", "×"))
    if p and p.get("encoder"):
        bits.append(p["encoder"])
    if made:
        t = time.localtime(made)
        bits.append(f"made {t.tm_mday} {time.strftime('%b %H:%M', t)}")
    return " · ".join(bits)


class Encoder:
    """Feed it H×W×3 uint8 frames; close() finishes the file. Writes next to the target and moves it
    into place at the end, so a cancelled or failed render never leaves half a video under its name."""

    def __init__(self, ffmpeg: Path, out: Path, size: tuple[int, int], fps: int, draft: bool = False):
        W, H = size
        self.out = out
        out.parent.mkdir(parents=True, exist_ok=True)
        self.tmp = out.with_name(out.stem + ".part.mp4")
        self.log = tempfile.TemporaryFile()
        cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
               # converted with the BT.709 matrix and tagged as such: what a phone assumes for HD video
               # (ffmpeg's default matrix is BT.601, which shifts the colours a little)
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
               "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
               # level 4.2 holds up to 1080p; 1440 × 2560 needs 5.1 (any phone of the last years plays it)
               "-an", *_codec(ffmpeg, draft), "-profile:v", "high", "-level", "4.2" if W * H <= 2_228_224 else "5.1",
               "-movflags", "+faststart", str(self.tmp)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log,
                                     creationflags=_NO_WINDOW)

    def write(self, frame) -> None:
        try:
            self.proc.stdin.write(frame.tobytes())
        except (BrokenPipeError, OSError):
            self._fail()

    def close(self) -> Path:
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            self._fail()
        self.log.close()
        self.tmp.replace(self.out)
        return self.out

    def abort(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        self.proc.kill()
        self.proc.wait()
        self.log.close()
        self.tmp.unlink(missing_ok=True)

    def _fail(self):
        self.proc.kill()
        self.proc.wait()
        self.log.seek(0)
        msg = self.log.read().decode("utf-8", "replace").strip().splitlines()
        self.log.close()
        self.tmp.unlink(missing_ok=True)
        raise VideoError("ffmpeg stopped: " + (msg[-1] if msg else "no message"))
