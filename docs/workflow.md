# Workflow: folders, names, stacking

How to keep the folders so the database can read them, when to restack, and how to add a night. What the
database does with all this is in [library.md](library.md); StackingWizard itself in
[stackingwizard.md](stackingwizard.md).

## Folder layout and names

Four rules:

- `Raw_Seestar` stays as the scope wrote it.
- A stack keeps the wizard's name, and its receipt goes wherever it goes.
- Every finished image says in its name which stack it came from.
- Everything else (why, which tools, when it was posted) is a note in the database, not part of a file name.

**Raw_Seestar:** as it is. Avoid splitting a target's `_sub` folder by night (`NGC 7331_sub_secondnight`):
the timestamps already tell nights apart. When the wizard should only see some nights, use a stacking
set (see *Adding a night* below) instead.

**PROCESSED, one folder per target:**

```
PROCESSED/
  NGC7331/
    stacks/   NGC_7331_drizzle2x_wizardstack_218f.fits   + NGC_7331_drizzle2x_wizardstack_218f_receipts.txt
              NGC_7331_drizzle2x_wizardstack_304f.fits   + NGC_7331_drizzle2x_wizardstack_304f_receipts.txt
    siril/    sequences, conversion.txt, masters, *_preAstroWizard.fit   (Siril era; intermediates can go)
    final/    NGC7331_SuperNova_304f_v1.tiff, …
  AstroWizard/
    JPGs/     NGC7331_SuperNova_304f_v1.jpg, …   (every target's JPGs and videos, one flat folder)
```

The TIFF goes in the target's `final/`, the JPG of the same name in `PROCESSED/AstroWizard/JPGs/`.

**Finished images:** `<ID>[_<Nickname>]_<stack>[_<variant>]_v<N>.<ext>`

| Part | What | Examples |
| --- | --- | --- |
| ID | catalog id without spaces; the database matches on it | `M45`, `NGC7331`, `IC1805` |
| Nickname | optional | `Pleiades`, `PacmanNebula`, `SuperNova` |
| stack | frames in the stack + `f`; combinations joined with `+`; Siril masters use their `STACKCNT` | `304f`, `218f+304f`, `814f` |
| variant | optional | `starless`, `labelled`, `zoomed`, `orb` (the video), `insta` |
| v<N> | processing round of that stack | `v1`, `v2` |

Words like `FINAL`, `improved`, `darker` and `1monthAfter` say something only to you; the stack and the
version number say the same in a way the database can read. `python -m photonlog names` proposes these
names for every processed image and renames on `--apply` (see *Names* in [library.md](library.md)).

## Saving from AstroWizard: one click, three names (to explore)

AstroWizard's Export panel has **Save all project files…**: the final image, the starless version and the
stars only, in one go, "named from your original file". Today each one is saved by hand, typing the name
three times and the right suffix. Seen in the dialog (not tried yet):

- **Into:** a folder, *Change…* (it offered `PROCESSED/IC1848`).
- **Prefix:** empty by default; the example under it, `IC_1848_mosaic_wizardstack_275f_final.jpg`, shows the
  stack's own name plus `_final`.
- **Formats:** JPEG, PNG, TIFF (16-bit), FITS (32-bit), any mix. Three images × three formats = *Save 9 files*.
- **Signature:** the same *My signature…* as the single saves, on or off.
- **Nothing is overwritten:** a name already taken gets a number.

To look at: run it once on a test image into an empty folder and write down the exact names it gives the
final, the starless and the stars-only files (the suffixes, and what a prefix does to them), where it puts
each format, and whether the number for a taken name goes before or after the suffix. Then:

- map those suffixes onto ours (`<ID>[_<Nickname>]_<stack>[_<variant>]_v<N>`, where the starless copy is the
  `_starless` variant): either rename after the save (`python -m photonlog names` already proposes names), or
  tell which prefix to type once so the three come out right;
- check that a starless JPG saved this way is the file the *Without the stars* card and the 3-D fly-in look
  for (`PROCESSED/AstroWizard/JPGs/<image>_starless.jpg`).

## Reprocessing a stack

- The expensive step is the linear stack (hours with drizzle). Keep each `*_wizardstack_*.fits` and its
  receipt that a finished image came from, and reprocess from it in AstroWizard as often as you like.
  No restack is needed for that.
- Restack only when the data changes: a new night, another mood, another selection.
- Drizzle 2× is about ten times slower: NGC 281's two plain stacks (667 frames) took 20 min, the drizzled
  667f 2 h 54 min; NGC 7331 218 frames took 44 min, 304 took 1 h 14 min, M33 871 took 4 h 12 min. Drizzled
  stacks are 0.6 to 1.2 GB each, plain ones about 100 MB.
- Can go: Siril intermediates (your `cleanup_intermediates.ps1` already does this), stacks no finished
  image came from (the NGC 281 plain stacks if `667f` is the one you use), and the `.jpg`/`_thn.jpg` sub
  previews in `Raw_Seestar` (18.5 GB) if you don't look at them. The database counts a sub from its `.fit`
  as well.
- When you try two moods or settings on the same data, the frame count in the name already tells them
  apart (`487f` and `203f`), and the receipt says which mood it was.

## Adding a night without restacking everything (NGC 7331)

NGC 7331 has Sep 11 (325 × 10 s, stacked to `218f`, 0.61 h) and Oct 12 (360 × 20 s, `304f`, 1.69 h), one
drizzled wizard stack per night. Three ways to combine nights:

**A. Stack the two stacks (minutes).** Register the two masters on their stars and average them weighted
by noise. StackingWizard does this on *The Handoff* (add other nights' stacks), Siril does it too (as for
M31). Image-count weighting would weigh them 218 : 304, but a 20 s sub carries more signal than a 10 s
one; noise weighting comes out close to the integration ratio (0.61 : 1.69). Costs: one more resampling
(slightly softer), no per-pixel rejection beyond what each night already had, and the two canvases differ
in rotation and size, so crop to the overlap. The wizard writes the frame count as `NCOMBINE`, while
Siril's own stacks use `STACKCNT`, so check that Siril reports the right counts.

**B. One wizard run over both nights (best, overnight).** One registration, one rejection, one drizzle.
The wizard handles several nights (M33, M45, NGC 457) and mixed 10 s + 20 s in one drizzle (NGC 281). At
12 to 18 s per frame in past drizzle runs, 522 frames take about 1¾ to 2½ h. It needs both nights' subs
in one input folder: a **stacking set** (`python -m photonlog stackset`), a folder of NTFS hard links to
the chosen subs. Hard links take no extra space and leave `Raw_Seestar` untouched, and the wizard's
caches, sketch, stack and receipt land in the set's folder instead of the raw one.

**C. Look first, drizzle last.** Stack each new night without drizzle to check it (minutes), and drizzle
only the combined stack you are going to process.

More light isn't always the better image: for NGC 7331 the one-night `304f` looked better than the two
nights together (2026-10-18), so it stays the deep image and no combined stack is kept. Compare before
replacing a version.

**For the supernova:**

- Keep each night as its own stack and process them the same way (same stretch). The supernova is a
  different brightness on Sep 11 and Oct 12, and that difference is the story: side by side, a blink GIF,
  or a light curve.
- A combined stack shows the average brightness. With sigma-clipping over many nights, a transient that is
  bright on only a few of them can be partly rejected the way a satellite trail is. Check the supernova's
  pixels in any combined stack.
- Start the next night from the stack's centre (RA 339.525°, Dec 34.441°, in the `304f` header) so the
  nights overlap as much as possible.

## Where to get more exact information

| What | Source | What it gives |
| --- | --- | --- |
| Subs used per stack and night | receipts; Siril `.seq` + `conversion.txt` | real frames, hours and nights per version; % used per night (`python -m photonlog stacks`) |
| Why frames were dropped | used and graded-out frames by time (receipts) next to hourly cloud cover, humidity and wind for the site (Open-Meteo's free historical weather API) | "clouds from 01:10" vs "target too low" vs "dew" |
| Quality per frame | `[ok]` lines: stars matched, registration error, gain | a quality strip per night; best nights per target |
| Which stack a final came from | the stack in the file name; `config/versions.yaml` for an image whose name can't say it | lineage without guessing |
| Processing chain | AstroWizard writes no project or log file by itself; *Copy console* copies its commands, which you could save next to the TIFF (e.g. `<image>_astrowizard.txt`) | what was done to each image |
| Field, scale, rotation of a stack | plate-solve each stack once (the wizard's FITS has a centre but no WCS) | framing for the next night, crops at full resolution |
| Seeing | Siril's registered `.seq` has FWHM per frame; receipts don't | FWHM per night for the Siril-era stacks |
