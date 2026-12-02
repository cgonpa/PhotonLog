"""Download the OFL typefaces the cards use into assets/fonts.

JetBrains Mono (data / labels) and Inter (narrative text) for the technical
design; Inter's variable font (thin to bold, with display optical sizes) for the
"glass" design. All are free
under the SIL Open Font License. If this script cannot reach GitHub, the templates fall
back to Cascadia Mono / Segoe UI which ship with Windows.
"""

from __future__ import annotations

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "assets" / "fonts"

SOURCES = [
    ("https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip",
     ["JetBrainsMono-Regular.ttf", "JetBrainsMono-Medium.ttf", "JetBrainsMono-Bold.ttf"]),
    ("https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip",
     ["Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "InterVariable.ttf"]),
]

# single variable-font files (no archive): (url, saved name)
FILES = [
    # imaging database page (python -m explorer); it falls back to Google Fonts while online
    ("https://github.com/google/fonts/raw/main/ofl/manrope/Manrope%5Bwght%5D.ttf", "Manrope.ttf"),
    ("https://github.com/google/fonts/raw/main/ofl/dmsans/DMSans%5Bopsz%2Cwght%5D.ttf", "DMSans.ttf"),
]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "astrocard-font-fetch"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def main() -> int:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    ok = True
    for url, wanted in SOURCES:
        if all((FONT_DIR / w).exists() for w in wanted):
            print(f"already present: {', '.join(wanted)}")
            continue
        print(f"downloading {url} ...")
        try:
            data = fetch(url)
        except Exception as e:  # noqa: BLE001
            print(f"  failed: {e}")
            ok = False
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            for w in wanted:
                match = next((n for n in names if n.replace("\\", "/").endswith("/" + w) or n == w), None)
                if match is None:
                    print(f"  {w}: not found in archive")
                    ok = False
                    continue
                (FONT_DIR / w).write_bytes(z.read(match))
                print(f"  saved {w}")
    for url, name in FILES:
        if (FONT_DIR / name).exists():
            print(f"already present: {name}")
            continue
        print(f"downloading {name} ...")
        try:
            (FONT_DIR / name).write_bytes(fetch(url))
            print(f"  saved {name}")
        except Exception as e:  # noqa: BLE001
            print(f"  failed: {e}")
            ok = False
    if not ok:
        print("Some fonts are missing; the cards will use Cascadia Mono / Segoe UI / Georgia as fallbacks.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
