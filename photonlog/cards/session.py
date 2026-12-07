"""Session input: what the user fills in per night, loaded from YAML."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from pathlib import Path

import yaml

from ..core.paths import remap
from .config import CARD_ASPECT, CARD_SIZES, ROOT


@dataclass
class Session:
    object: str
    photo: str
    location: str
    date: date
    description: str = ""
    description_es: str = ""              # manual Spanish translation of `description` (--lang es/both)
    session_start: str | None = None      # local "HH:MM"
    session_end: str | None = None
    capture_time: str | None = None
    exposure: str | None = None           # free text, e.g. "90 × 10 s"
    light_text: str | None = None         # optional lead sentence for the "when that light left" card
    light_text_es: str | None = None      # manual Spanish translation of `light_text`
    ladder: str = "merged"                # distance ladder: "merged" into the light card, "separate" card, or "off"
    aspect: str = "3:4"                   # the card's shape: "3:4" (1080 × 1440) or "4:5" (1080 × 1350), config.CARD_SIZES
    focus: tuple[float, float] = (0.5, 0.5)   # point of the photo (x, y in 0..1) centred in the crop
    zoom: float = 1.0                         # 1 = cover-fit, 2 = 2× magnification
    overrides: dict = field(default_factory=dict)   # ObjectInfo fields to override
    online: bool = False
    integration_min: float | None = None  # total integration in minutes (FITS LIVETIME / 60); default: subs × exposure
    software: str = ""                    # free text, e.g. "Seestar app, Siril, GraXpert"
    telescope: str | None = None          # as the scan names it (TELESCOP, telescope_names): "Seestar S30 Pro";
                                          # None: the S50 Pro's words
    nights: list[date] = field(default_factory=list)   # every night in the stack when it spans several; `date` is
                                                        # the one the altitude curve and sky dome show
    # "What's in this frame": the plate-solved objects named on the card, each {key, name, type, distance_ly,
    # count, main, x, y, r} with x, y, r as fractions of the photo's width and height (r of its width)
    frame_labels: list[dict] = field(default_factory=list)
    frame_stars: int | None = None        # the stars Siril found in the photo, for the same card's sentence
    # the tour video (photonlog/video): {stops: [{key, hold, mode}], format, opening, res}, the stops in the
    # order visited
    tour: dict | None = None
    # the same photo with the stars taken out (<image>_starless.jpg beside it), for the card without the stars
    # and the zoom video's fade
    starless: str | None = None
    # Seestar against Hubble or Webb: survey.compare_for_version's pictures and credit. Looked up by the page
    # on every render, not kept in the YAML
    compare: dict | None = None
    # the stars of the photo with their Gaia distances (library/stardist.py: its stars plus its summary), for
    # the card *The stars in this photo*; looked up by the page on every render, not kept in the YAML
    stardist: dict | None = None
    source_path: Path | None = None

    def _resolve(self, photo: str) -> Path:
        p = Path(remap(photo)).expanduser()
        if p.is_absolute():
            return p
        candidates = []
        if self.source_path is not None:
            candidates.append(self.source_path.parent / p)
        candidates += [ROOT / p, Path.cwd() / p]
        for c in candidates:
            if c.exists():
                return c
        raise FileNotFoundError(f"Photo not found: {photo} (looked in {[str(c) for c in candidates]})")

    def resolve_photo(self) -> Path:
        return self._resolve(self.photo)

    def to_yaml(self) -> str:
        d = asdict(self)
        d.pop("source_path", None)
        d.pop("compare", None)
        d.pop("stardist", None)
        d["date"]= self.date.isoformat()
        d["focus"] = list(self.focus)
        if self.zoom == 1.0:
            d.pop("zoom")
        if not d["overrides"]:
            d.pop("overrides")
        if len(self.nights) > 1:
            d["nights"] = [n.isoformat() for n in self.nights]
        else:
            d.pop("nights")
        if d.get("ladder") == "merged":
            d.pop("ladder")
        if d.get("aspect") == CARD_ASPECT:
            d.pop("aspect")
        if not d["frame_labels"]:
            d.pop("frame_labels")
        d = {k: v for k, v in d.items() if v not in (None, "", False)}
        return yaml.safe_dump(d, sort_keys=False, allow_unicode=True)


_OVERRIDE_KEYS = ("common_name", "type", "constellation", "ra_deg", "dec_deg",
                  "distance_ly", "size_arcmin", "magnitude")


LADDER_MODES = ("merged", "separate", "off")


def _ladder_mode(v) -> str:
    v = str(v or "merged").strip().lower()
    if v not in LADDER_MODES:
        raise ValueError(f"ladder must be one of {', '.join(LADDER_MODES)}, not '{v}'")
    return v


def _day(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    return date.fromisoformat(v) if isinstance(v, str) else v


def session_from_dict(raw: dict, source_path: Path | None = None) -> Session:
    missing = [k for k in ("object", "photo", "location", "date") if k not in raw]
    if missing:
        raise ValueError(f"Session is missing required fields: {', '.join(missing)}")
    d = _day(raw["date"])
    focus = raw.get("focus") or (0.5, 0.5)
    overrides = dict(raw.get("overrides") or {})
    # also accept overrides as top-level keys with an _override suffix (e.g. common_name_override)
    for k in _OVERRIDE_KEYS:
        v = raw.get(f"{k}_override")
        if v is not None:
            overrides[k] = v

    def _t(v):
        # YAML may parse "22:10" as sexagesimal int (1330); normalise to "HH:MM"
        if v is None or v == "":
            return None
        if isinstance(v, int):
            return f"{v // 60:02d}:{v % 60:02d}"
        return str(v)

    return Session(
        object=str(raw["object"]), photo=str(raw["photo"]), location=str(raw["location"]), date=d,
        description=str(raw.get("description") or "").strip(),
        description_es=str(raw.get("description_es") or "").strip(),
        session_start=_t(raw.get("session_start")), session_end=_t(raw.get("session_end")),
        capture_time=_t(raw.get("capture_time")), exposure=raw.get("exposure"),
        light_text=(str(raw["light_text"]).strip() or None) if raw.get("light_text") else None,
        light_text_es=(str(raw["light_text_es"]).strip() or None) if raw.get("light_text_es") else None,
        ladder=_ladder_mode(raw.get("ladder", "merged")),
        aspect=str(raw["aspect"]) if str(raw.get("aspect")) in CARD_SIZES else CARD_ASPECT,
        focus=(float(focus[0]), float(focus[1])), zoom=float(raw.get("zoom") or 1.0), overrides=overrides,
        online=bool(raw.get("online", False)),
        integration_min=float(raw["integration_min"]) if raw.get("integration_min") else None,
        software=str(raw.get("software") or "").strip(),
        telescope=str(raw["telescope"]) if raw.get("telescope") else None,
        nights=sorted(_day(n) for n in (raw.get("nights") or [])),
        frame_labels=[dict(x) for x in raw.get("frame_labels") or [] if isinstance(x, dict) and "x" in x and "y" in x],
        frame_stars=int(raw["frame_stars"]) if raw.get("frame_stars") else None,
        tour=dict(raw["tour"]) if isinstance(raw.get("tour"), dict) else None,
        starless=str(raw["starless"]) if raw.get("starless") else None,
        source_path=source_path,
    )


def load_session(path: str | Path) -> Session:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return session_from_dict(raw, source_path=path.resolve())
