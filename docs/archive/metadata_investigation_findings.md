# Metadata Investigation: What's Actually in Our Siril/Seestar Files

**Method:** Empirically dumped complete FITS headers (astropy.io.fits) and TIFF tags (PIL +
tifffile) from real files on disk, no assumptions from generic Siril docs. Sample set: the
M33 session (`PROCESSED/M33_combined`), cross-checked against M31 and M13 sessions and
against the raw Seestar telescope output (`Raw_Seestar/`).

## 1. File types that actually exist on disk

The folder layout is richer than "raw subs + one master" — there are five genuinely
distinct kinds of file, each with different metadata completeness:

| # | File | Example | What it is |
|---|------|---------|------------|
| 1 | Telescope raw sub | `Raw_Seestar/M 33_sub/Light_M 33_10.0s_IRCUT_*.fit` | Single 10s exposure straight off the Seestar S50, still Bayer-mosaiced (2D array, `BAYERPAT=GRBG`), uint16 |
| 2 | Telescope onboard stack | `Raw_Seestar/M 33/Stacked_NNN_M 33_..._.fit` | The scope's own live-stack preview at N frames, already debayered to RGB + already has a WCS solve (done onboard) |
| 3 | Siril-converted sub | `PROCESSED/M33_combined/M33_00001.fit` | Same single sub, debayered to RGB by Siril's conversion step, metadata otherwise ~identical to #1 |
| 4 | Siril stacked master | `PROCESSED/M33_combined/r_M33_stacked.fit` | The full multi-night stack (814 of 815 subs). RGB float32. **No WCS yet.** |
| 5 | Post-processed FITS | `PROCESSED/M33_combined/M33_preAstroWizard.fit` | Cropped, background-extracted, **plate-solved**, photometrically color-calibrated. This is the file handed off to the external "AstroWizard" tool. |
| 6 | TIFF export (Siril-native) | `PROCESSED/M31_combined/r_M31_LRGBStreched.tif` | Siril's own "Save as TIFF" — embeds the **entire FITS header as text** in the `ImageDescription` tag |
| 7 | TIFF export (round-tripped) | `PROCESSED/M31_combined/01_FINAL_M31_GIMP_Processed.tif` | Same image after a GIMP edit — the embedded FITS text is **gone** |
| 8 | TIFF export (3rd-party tool) | `PROCESSED/AstroWizard/M33_FINAL_AstroWizard.tiff` | Output of "AstroWizard" — `ImageDescription` is just `{"shape": [3759, 1991, 3]}`, zero astronomy metadata |

No `.tif` files exist in the M33 folder at all — only `.fit`. The M31 folder was the only
one with usable TIFF examples, so several checks below use M31 in place of M33 for the
TIFF cases. Behavior is otherwise consistent between the two sessions.

## 2. Answers to the specific questions

### LIVETIME and STACKCNT
Both exist, but only from the **stacked master onward** (#4 and later) — individual subs
(#1, #3) never have them, since "stack count" is meaningless for a single frame.

- `STACKCNT` = number of frames actually included in that stack (e.g. 814, out of 815
  registered — Siril's `.seq` file shows `nb_selected 814`, one frame was rejected).
- `LIVETIME` = **not a naive `STACKCNT × EXPTIME` multiplication.** In the M33 master it
  happened to match exactly (814 × 10s = 8140s = `LIVETIME`). But in the M31
  `r_M31_LRGBStreched.tif` example, `STACKCNT=640` and `EXPTIME=10s` would predict 6400s,
  while the actual `LIVETIME=3730s`.

  > **Correction (2026-10-16):** the cause is not FWHM weighting (that stack was weighted by
  > image count). The M31 final is a stack of four Seestar onboard stacks (25, 79, 82 and 85
  > frames) plus a Siril stack of 369 subs. The onboard `Stacked_*.fit` files carry `STACKCNT`
  > but no `LIVETIME`, so Siril counted each of them as a single 10 s exposure:
  > 4 × 10 s + 3690 s = 3730 s. The real integration is 640 × 10 s = 6400 s. StackingWizard
  > stacks have their own trap: `LIVETIME` is `NCOMBINE` × one exposure, wrong for a stack that
  > mixes 10 s and 20 s subs (NGC 281 667f: 6670 s written, 8270 s real). The imaging database
  > therefore sums the exposures of the subs a stack used (receipts, Siril sequences) and the
  > cards' autofill (`photonlog/core/fitsmeta.py`) takes `STACKCNT × EXPTIME` when it is larger
  > than `LIVETIME`.

### EXPTIME / EXPOSURE
- Individual subs carry both `EXPTIME` and `EXPOSURE` (identical values) — this is the
  per-sub exposure (10s in all our examples), never summed.
- The stacked master only carries `EXPTIME` (still the per-sub value, 10s) — it is **not**
  overwritten with a summed value. `TOTALEXP` also stays at the single-sub value (10s) even
  in the master — that keyword name is misleading; don't use it for integration time.

### DATE-OBS / DATE-LOC
- `DATE-LOC` **does not exist anywhere** — not in subs, not in masters, not in the TIFF.
  Not a Siril/Seestar keyword in this pipeline.
- `DATE-OBS` on a sub = that sub's own capture start (reliable).
- `DATE-OBS` on the **stacked master is surprising**: it is copied from a single frame's
  header, but that frame is **neither the first sub, the last sub, nor Siril's own
  registration-reference frame** (`r_M33_.seq` records reference index 499, whose filename
  doesn't match the `FILENAME` keyword copied into the master's header either). Don't treat
  master `DATE-OBS`/`FILENAME` as meaningful for session timing — it's an artifact of
  whichever frame's header Siril happened to carry forward.
- **What does work:** `EXPSTART` and `EXPEND` (Julian Date) on the stacked master. Verified
  by direct comparison — `EXPSTART` converts to exactly the first sub's `DATE-OBS`
  (2026-09-11T21:10:04.43) and `EXPEND` to exactly the last sub's `DATE-OBS`
  (2026-09-14T21:41:14.20), correctly spanning the full 3-night session (72.5 hours).

### WCS / plate-solve keywords
- **Absent** from the plain stacked master (#4, `r_M33_stacked.fit`) — no `CRVAL1/2`, no
  `CTYPE`, nothing. Plate solving is a separate, later step in this workflow.
- **Present and complete** in the post-processed file (#5, `M33_preAstroWizard.fit`):
  `CTYPE1/2` (`RA---TAN-SIP`/`DEC--TAN-SIP`), `CRVAL1/2`, `CRPIX1/2`, `CDELT1/2` +
  `PC1_1..PC2_2` (M33) or `CD1_1..CD2_2` (telescope onboard stacks use the `CD` form
  instead of `CDELT`+`PC` — both conventions appear depending on which tool solved it),
  full SIP distortion terms (`A_*`, `B_*`, `AP_*`, `BP_*`), and a `PLTSOLVD=T` flag.
  **Always check `PLTSOLVD` before trusting `CRVAL1/2` as an actual plate solve** — the
  un-solved master still has plain `RA`/`DEC` keywords (mount's nominal pointing, not a
  measured solve) which look superficially similar but are far less accurate.
- Interesting side effect: `FOCALLEN` changes between the raw sub (260 mm, the nominal
  design value) and the plate-solved file (266.5 mm) — the astrometric solve derives an
  actual focal length from measured plate scale and overwrites the nominal one.
- The telescope's own onboard "Stacked_*.fit" files (#2) already contain a WCS solve too
  (done in-camera), with a lower-order SIP (order 2 vs order 3 from Siril/PCC) — a usable
  but cruder solve if the Siril pipeline step is ever skipped.

### SITELAT / SITELONG
Present in **every** FITS file type checked (raw sub, converted sub, both masters, onboard
stack) — this is populated straight from the Seestar's GPS, not a manual Siril setting.
It does drift slightly between sessions/nights (in the M33 set the position moved
between nights — GPS jitter or the scope set up somewhere
else). The master's `SITELAT/SITELONG` is just one reference
frame's single reading, not an average — treat as approximate, good enough for a
city/region label, not for precision mapping.

### OBJECT, FILTER, GAIN, CCD-TEMP, INSTRUME, TELESCOP, FOCALLEN, XPIXSZ
- `OBJECT`, `FILTER` (always `'IRCUT'` — the Seestar is one-shot-color, this is not a
  narrowband filter wheel position), `GAIN`, `CCD-TEMP`, `TELESCOP` (`'S50 Pro_8a9c47f8'`),
  `FOCALLEN`, `XPIXSZ`/`YPIXSZ` — **all present** in every FITS file type, sub through
  master.
- `INSTRUME` **does not exist anywhere** in this pipeline. Siril/ZWO use `TELESCOP` for
  the device identity instead; don't look for `INSTRUME`.
- `CCD-TEMP` on the master is a single reference-frame snapshot (e.g. 19.06°C), not a
  session average — sensor temp visibly drifts several degrees across a multi-night session
  in the sub-by-sub data.

### TIFF metadata carry-through
- A TIFF saved **directly by Siril** (`r_M31_LRGBStreched.tif`) embeds the **complete FITS
  header as literal text** in TIFF tag 270 (`ImageDescription`) — confirmed to include
  `STACKCNT`, `LIVETIME`, `EXPSTART/EXPEND`, full WCS+SIP, `SITELAT/SITELONG`, everything.
  This is genuinely parseable: it's the same header serialization as a `.fit` file, just
  stored as a string instead of in FITS blocks — `astropy.io.fits.Header.fromstring()` can
  parse it directly.
- The moment that TIFF is **re-saved by another app** (GIMP, in our example), tag 270 is
  gone entirely — only generic TIFF tags (`ImageWidth`, `Software='GIMP'`-type tags, strip
  offsets) survive.
- A TIFF from a **third-party tool** (AstroWizard) never had Siril's header to begin with —
  its `ImageDescription` is just `{"shape": [...]}`, and there's no ICC/EXIF path back to
  the acquisition metadata either.
- **Practical implication:** if the user uploads a `.tif`, whether it's useful is entirely
  a question of provenance, not just file extension — "was this the direct Siril export, or
  has it been through anything else since." The app can't tell from the TIFF alone; it has
  to actually check for tag 270 and see if it parses as a FITS header.

## 3. Recommendations for the metadata-autofill feature

| Field | Read from | Why |
|---|---|---|
| Total integration time | `LIVETIME` on the stacked master (or `M33_preAstroWizard.fit`-equivalent — value is identical, carried through unchanged by the plate-solve step) | Only reliable summed/weighted total; verified correct in both plain and weighted-stack cases |
| Sub count | `STACKCNT` on the same file | Direct count of frames actually stacked (post-rejection) |
| Session date/time range | `EXPSTART` + `EXPEND` (Julian Date → convert with `astropy.time.Time(val, format='jd')`) on the stacked master | Verified to exactly match first/last sub timestamps across a 3-night session; `DATE-OBS` on the master does **not** reliably do this |
| RA/Dec (plate-solved position) | `CRVAL1`/`CRVAL2` **only when `PLTSOLVD=T` is also present** — i.e. from the post-plate-solve FITS (`*_preAstroWizard.fit` or equivalent), not the plain stacked master | The plain master has no WCS at all; its bare `RA`/`DEC` keywords are just the mount's nominal pointing, not a measured solve |
| Location (lat/long) | `SITELAT`/`SITELONG` from the stacked master | Present everywhere, good enough for a location label; don't expect sub-second precision or a session average |
| Object name, filter, gain, temp, telescope, focal length, pixel size | Stacked master or plate-solved file, whichever is used as the single source of truth | All present and consistent; pick post-plate-solve file if you also need WCS, since it carries everything the plain master has plus WCS |
| TIFF uploads | Parse tag 270 (`ImageDescription`) as FITS-header text if present (`fits.Header.fromstring(text, sep='\n')` works directly on it); if absent or it's just a JSON shape blob, there is no astro metadata to recover from that TIFF | Only Siril-direct exports carry it; anything round-tripped through another editor has lost it |

### What should stay manual input
- **Anything beyond GPS-level location** — no elevation/altitude keyword exists anywhere,
  and lat/long is only reference-frame precision (~city-block level at best), not
  survey-grade.
- **Sky quality / Bortle class / seeing conditions** — no such keyword exists in any file;
  purely a user judgment call.
- **Narrative/processing description** ("stacked in Siril, calibrated in PixInsight,"
  credit lines, etc.) — nothing in the metadata describes the human workflow beyond Siril's
  own terse `HISTORY` lines (which are implementation detail, not user-facing prose).
- **Any TIFF that isn't a direct, unedited Siril export** — if the user's only artifact is
  a GIMP/Photoshop/AstroWizard-touched TIFF, the app should not attempt metadata
  extraction from it at all and should prompt for the values manually (or ask the user to
  also provide the original `.fit` stack alongside it).
