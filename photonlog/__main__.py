"""python -m photonlog [serve | build | solve | stacks | stackset | names | cards | video] — the local imaging database.

  python -m photonlog                  scan your Seestar folders, then serve and open the page
  python -m photonlog build            only (re)scan and write cache/ (--allow-missing: scan an emptied folder)
  python -m photonlog serve --no-scan  serve what the last scan found
  python -m photonlog solve IMAGE      plate-solve a finished image with Siril and list what's in it
  python -m photonlog stacks           every stack (StackingWizard, Siril) and the subs in it, night by night
  python -m photonlog stackset NGC7331 --nights 2026-09-11 2026-10-12   hard-linked subs to stack those nights
  python -m photonlog ingest           copy the nights not copied yet off the scope into raw_dir, each file checked
  python -m photonlog sort --from DIR  copy subs kept some other way (renamed, by date) in, sorted as the scope sorts them
  python -m photonlog stores           the scope, raw_dir, archive_dir: connected or not, free space, what's waiting
  python -m photonlog archive --before 2026-06-01   older nights to archive_dir (recall brings them back)
  python -m photonlog names            proposed names for processed images (--apply renames, --undo puts back)
  python -m photonlog cards render sessions/x.yaml   the Instagram cards (see docs/cards.md)
  python -m photonlog video M13 M13_312f_v2.jpg      a tour video of a plate-solved image (--format, --lang, --draft)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            # "Hα" on a cp1252 console; line-buffered so a piped log shows up as it happens
            stream.reconfigure(errors="replace", line_buffering=True)
        except AttributeError:
            pass
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["cards"]:
        from .cards.cli import main as cards_main
        return cards_main(argv[1:])
    if argv[:1] == ["video"]:
        from .video.cli import main as video_main
        return video_main(argv[1:])
    if argv[:1] == ["stacks"]:
        from .library.stacks import main as stacks_main
        return stacks_main(argv[1:])
    if argv[:1] == ["names"]:
        from .library.names import main as names_main
        return names_main(argv[1:])
    if argv[:1] == ["import"]:
        from .library.carry import main as import_main
        return import_main(argv[1:])
    if argv[:1] == ["sort"]:
        from .library.loose import main as sort_main
        return sort_main(argv[1:])
    if argv[:1] in (["ingest"], ["stores"], ["archive"], ["recall"]):
        from .library.stores import main as stores_main
        return stores_main(argv[1:], argv[0])
    if argv[:1] == ["stackset"]:
        from .library.stackset import main as stackset_main
        return stackset_main(argv[1:])

    ap = argparse.ArgumentParser(prog="python -m photonlog", description="Local imaging database for Seestar sessions.",
                                 epilog="Also: python -m photonlog stacks [--csv FILE], python -m photonlog stackset TARGET [--nights …], "
                                        "python -m photonlog cards render SESSION.yaml, "
                                        "python -m photonlog import --from OTHER_PHOTONLOG [--map FROM=TO]")
    ap.add_argument("command", nargs="?", choices=["serve", "build", "solve"], default="serve")
    ap.add_argument("images", nargs="*", type=Path, help="solve: finished image(s) to plate-solve")
    ap.add_argument("--port", type=int, default=8765, help="first port to try (default 8765)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the page in a browser")
    ap.add_argument("--no-scan", action="store_true", help="serve without rescanning first")
    ap.add_argument("--allow-missing", action="store_true",
                    help="scan even when a folder that held files last time is missing or empty")
    ap.add_argument("--target", help="solve: catalog id the image shows, if its file name doesn't say")
    ap.add_argument("--pixel-size", type=float, help="solve: effective pixel size in µm (default: try 1.45, 2.9)")
    ap.add_argument("--telescope", help='solve: the telescope that took the image, e.g. "Dwarf mini" (default: the '
                                        "target's nights', else the file header's, else your main one)")
    args = ap.parse_args(argv)

    from .library.build import build, load_config
    if args.command == "solve":
        from .library.platesolve import SolveError, run
        if not args.images:
            ap.error("solve needs at least one image")
        siril_cli = load_config().get("siril_cli")
        failed = 0
        for image in args.images:
            try:
                run(image, args.target, args.pixel_size, siril_cli, telescope=args.telescope)
            except SolveError as e:
                print(f"{image.name}: {e}")
                failed += 1
        return 1 if failed else 0
    if args.command == "build" or not args.no_scan:
        from .library.guard import MissingFolders
        try:
            build(allow_missing=args.allow_missing)
        except MissingFolders as e:
            print(e)
            if args.command == "build":
                return 1
            print("Serving the last scan.")
    if args.command == "serve":
        from .web.server import serve
        serve(args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
