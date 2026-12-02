"""Best-effort session metadata extraction from an uploaded FITS (.fit/.fits) or
Siril-exported TIFF (.tif/.tiff with the FITS header embedded in tag 270) file.

Dispatch is by content, not filename: we try to open the bytes as FITS first, and
only fall back to the TIFF tag-270 route if that fails — some ".fit" files aren't
what they claim and some ".tif" files carry no astro metadata at all, so the
extension is never trusted on its own (see docs/archive/metadata_investigation_findings.md).

Extraction rules, validated against real Siril/Seestar files:
  - integration time   <- LIVETIME, except where it is known to be short: a Siril stack of the
                          Seestar's onboard stacks counts each input without LIVETIME as one
                          exposure (the M31 final says 3,730 s for 640 frames), so when
                          STACKCNT * EXPTIME is larger, that is used. StackingWizard writes
                          NCOMBINE * one exposure, which is wrong for a stack mixing 10 s and
                          20 s subs; only its receipt knows (python -m photonlog stacks).
  - sub count           <- STACKCNT (Siril), else NCOMBINE (StackingWizard)
  - session start/end   <- EXPSTART / EXPEND (Julian Date, UTC) — not DATE-OBS/DATE-LOC,
                          which are unreliable or absent on the stacked master
  - RA/Dec               <- CRVAL1/CRVAL2, only when PLTSOLVD is present and true;
                          otherwise there is no usable plate-solved position
  - object name         <- OBJECT if present (every file type carries it); otherwise the
                          first '_'-separated token of the filename, minus a Siril "r_" prefix
  - exposure/gear       <- STACKCNT + EXPTIME (per-sub seconds, unchanged by stacking) + FILTER,
                          whichever of the three are present — not a substitute for LIVETIME
INSTRUME and DATE-LOC are not looked for — confirmed absent from this pipeline.
"""

from __future__ import annotations

import io
import re
import warnings
from dataclasses import dataclass, field
from datetime import datetime

from astropy.io import fits
from astropy.time import Time

FIELD_LABELS = {
    "integration_time": "total integration time",
    "sub_count": "sub count",
    "session_start": "session start time",
    "session_end": "session end time",
    "ra_dec": "RA/Dec",
    "object_name": "object name",
    "exposure_gear": "exposure / gear line",
    "location": "GPS location",
}


@dataclass
class ExtractedMetadata:
    integration_time_s: float | None = None
    sub_count: int | None = None
    session_start_utc: datetime | None = None
    session_end_utc: datetime | None = None
    ra_deg: float | None = None
    dec_deg: float | None = None
    site_lat_deg: float | None = None
    site_lon_deg: float | None = None
    object_name: str | None = None
    exptime_s: float | None = None
    filter_name: str | None = None
    header_found: bool = False     # a header was located and looked like real FITS/Siril metadata
    source: str | None = None      # "FITS header" / "TIFF tag 270 (embedded FITS header)"
    parse_note: str | None = None  # why header_found is False, when it is
    missing: dict[str, str] = field(default_factory=dict)   # field name -> human message


def _header_from_fits(data: bytes) -> tuple[fits.Header | None, str | None]:
    try:
        with fits.open(io.BytesIO(data)) as hdul:
            for hdu in hdul:
                if hdu.header:
                    return hdu.header, None
        return None, "FITS file opened but contains no header"
    except Exception as e:
        return None, f"Couldn't parse this as a FITS file ({e})"


def _looks_like_fits_header(header: fits.Header) -> bool:
    markers = ("SIMPLE", "STACKCNT", "LIVETIME", "NAXIS", "EXPSTART", "BITPIX", "OBJECT")
    return any(m in header for m in markers)


def _header_from_tiff(data: bytes) -> tuple[fits.Header | None, str | None]:
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
    except Exception as e:
        return None, f"Couldn't open this as a TIFF file ({e})"
    tag = getattr(img, "tag_v2", None)
    text = tag.get(270) if tag else None
    if not text:
        return None, "No ImageDescription (tag 270) in this TIFF — nothing embedded to read"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            header = fits.Header.fromstring(str(text), sep="\n")
    except Exception as e:
        return None, f"Tag 270 exists but isn't a FITS header ({e})"
    if not _looks_like_fits_header(header):
        return None, "Tag 270 exists but doesn't look like a Siril FITS header (likely re-saved by another tool)"
    return header, None


def _object_from_filename(filename: str) -> str | None:
    """Fallback when the header has no OBJECT: first '_'-separated token of the
    filename, after stripping a Siril registration/stack prefix like 'r_'."""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    stem = re.sub(r"^(?:r_)+", "", stem)
    first = stem.split("_", 1)[0].strip()
    return first or None


def extract_session_metadata(data: bytes, filename: str = "") -> ExtractedMetadata:
    """Try FITS first (works for .fit/.fits), then the TIFF tag-270 fallback.
    Never raises: an unparseable file just comes back with header_found=False."""
    header, note = _header_from_fits(data)
    source = "FITS header"
    if header is None:
        fits_note = note
        header, note = _header_from_tiff(data)
        source = "TIFF tag 270 (embedded FITS header)"
        if header is None and note is not None and note.startswith("Couldn't open this as a TIFF file"):
            # neither a FITS file nor an openable TIFF — surface both attempts, not just the last one
            note = f"Not a FITS file ({fits_note}); not a readable TIFF either ({note})"

    meta = ExtractedMetadata(header_found=header is not None, source=source if header is not None else None,
                              parse_note=note if header is None else None)
    if header is None:
        for key, label in FIELD_LABELS.items():
            meta.missing[key] = f"No metadata found in this file — enter {label} manually"
        return meta

    if "LIVETIME" in header:
        try:
            meta.integration_time_s = float(header["LIVETIME"])
        except (TypeError, ValueError):
            meta.missing["integration_time"] = "LIVETIME is present but not a number — enter integration time manually"
    else:
        meta.missing["integration_time"] = "Couldn't find integration time (LIVETIME) in this file — enter it manually"

    count_key = next((k for k in ("STACKCNT", "NCOMBINE") if k in header), None)
    if count_key:
        try:
            meta.sub_count = int(header[count_key])
        except (TypeError, ValueError):
            meta.missing["sub_count"] = f"{count_key} is present but not a number — enter sub count manually"
    else:
        meta.missing["sub_count"] = "Couldn't find sub count (STACKCNT, NCOMBINE) in this file — enter it manually"

    if "EXPSTART" in header:
        try:
            meta.session_start_utc = Time(float(header["EXPSTART"]), format="jd").datetime
        except (TypeError, ValueError):
            pass
    if meta.session_start_utc is None:
        meta.missing["session_start"] = "Couldn't find session start time (EXPSTART) in this file — enter it manually"

    if "EXPEND" in header:
        try:
            meta.session_end_utc = Time(float(header["EXPEND"]), format="jd").datetime
        except (TypeError, ValueError):
            pass
    if meta.session_end_utc is None:
        meta.missing["session_end"] = "Couldn't find session end time (EXPEND) in this file — enter it manually"

    solved = bool(header.get("PLTSOLVD", False))
    if not solved:
        meta.missing["ra_dec"] = "This file isn't plate-solved (PLTSOLVD not set) — enter RA/Dec manually"
    elif "CRVAL1" in header and "CRVAL2" in header:
        try:
            meta.ra_deg = float(header["CRVAL1"])
            meta.dec_deg = float(header["CRVAL2"])
        except (TypeError, ValueError):
            meta.missing["ra_dec"] = "CRVAL1/CRVAL2 present but not numeric — enter RA/Dec manually"
    else:
        meta.missing["ra_dec"] = "PLTSOLVD is set but CRVAL1/CRVAL2 are missing — enter RA/Dec manually"

    if "OBJECT" in header and str(header["OBJECT"]).strip():
        meta.object_name = str(header["OBJECT"]).strip()
    else:
        meta.object_name = _object_from_filename(filename) if filename else None
        if not meta.object_name:
            meta.missing["object_name"] = "Couldn't find object name (OBJECT) in this file — enter it manually"

    if "EXPTIME" in header:
        try:
            meta.exptime_s = float(header["EXPTIME"])
        except (TypeError, ValueError):
            pass
    if "FILTER" in header and str(header["FILTER"]).strip():
        meta.filter_name = str(header["FILTER"]).strip()
    if "STACKCNT" in header and meta.sub_count and meta.exptime_s and meta.integration_time_s is not None:
        # a Siril stack of onboard stacks: LIVETIME counted each onboard stack as a single exposure
        meta.integration_time_s = max(meta.integration_time_s, meta.sub_count * meta.exptime_s)
    if meta.sub_count is None and meta.exptime_s is None and meta.filter_name is None:
        meta.missing["exposure_gear"] = "Couldn't find sub count, per-sub exposure or filter in this file — enter it manually"

    if "SITELAT" in header and "SITELONG" in header:
        try:
            meta.site_lat_deg = float(header["SITELAT"])
            meta.site_lon_deg = float(header["SITELONG"])
        except (TypeError, ValueError):
            meta.missing["location"] = "SITELAT/SITELONG present but not numeric — pick the location manually"
    else:
        meta.missing["location"] = "Couldn't find GPS location (SITELAT/SITELONG) in this file — pick it manually"

    return meta
