# The imaging database (`photonlog`)

A local web page with every Seestar night, target and processed version: total hours, a
cumulative-hours chart, target cards, a timeline of sessions and stats, filterable by year, object
type, location and filter. It reads the folders the Seestar writes, so there is nothing to type in.

```bash
python -m photonlog
```

scans, starts a server on <http://127.0.0.1:8765/> and opens it (or double-click
`run_photonlog.bat`). After a new night or a new stack, press **Rescan** on the page. Other forms:

- `python -m photonlog build`: only scan, writing `cache/` (data + downscaled images)
- `python -m photonlog serve --no-scan --port 9000 --no-browser`

Settings live in `config/library.yaml`: where the raw Seestar folder and your processed images
are, the title lines, and names/types for targets the catalog doesn't know. Sites come from
`config/locations.yaml`, names, types and catalog facts from `data/objects.json`. Run
`python scripts/fetch_fonts.py` once to have the page's fonts (Manrope, DM Sans) offline.

## AstroBin's acquisition table

The *AstroBin* button under a processed picture or an onboard stack writes the acquisition table AstroBin's
*Import CSV* takes (edit the image on AstroBin → *Acquisition* → *Import CSV*): one row per night and exposure
with `date, filter, number, duration, gain, bortle, temperature`. A processed picture counts the frames of the
stack(s) it came from, night by night (shared out over the night's exposures when a stack used only some of
them); with no stack known, every night up to the day it was made. *Copy* or *Download .csv*.

AstroBin names a filter by its number in its equipment database (the number in the filter's page address,
`app.astrobin.com/equipment/explorer/filter/<number>/…`): list yours under `astrobin_filters` in
`config/library.yaml` (`LP: 12345`) and the CSV fills them in; otherwise the column is left blank to pick on
AstroBin. The temperature is the night's mean from *Look up weather*, where it was pressed. Nothing is sent
anywhere: the table is made in the page.

## The weather on your nights

*Look up weather* beside a target's Sessions heading asks [Open-Meteo](https://open-meteo.com) (free, no
account) for those nights' hourly clouds, temperature, humidity, dew point and wind. It sends the site's position
rounded to 0.1° (about 10 km) and the dates, nothing else, and only when pressed. A night older than a week comes
from the historical archive (ERA5), a recent one from the forecast service's record of past days; a day not in
their records yet is asked again next time. The hours are kept in `cache/weather.json`, so each night is asked
about once and a rescan never goes online.

The **Sky** column shows the mean cloud cover over the session's window and its lowest temperature; a blue drop
marks a night when the air came within 3 °C (5 °F) of its dew point, when optics fog without a dew heater. Hover
for the temperature range, humidity, dew point and wind. °F and mph where the browser's language is US English.

## Your notes and ratings

The pencil beside a night in a target's Sessions table, and the *Note* button under a picture, open a note
and 1 to 5 stars (click the same star again to clear them). Notes show under the night in Sessions, on the
Timeline and under the picture, and the search box finds them. They are kept in `config/notes.yaml` by target
name and then by night (`YYYY-MM-DD`) or file name, so a rescan or a moved library keeps them; you can edit the
file by hand too (then press Rescan). Like the rest of `config/`, git ignores it.

## Signal to noise: what more hours would buy

On the page of a nebula or a galaxy, *Measure from the subs* works out how clean the faint parts of the target are in
the stack behind its ★ picture, and how much more integration would help. It needs every night of that stack's raw
subs in the target's `_sub` folder (a stack whose subs were deleted, or a mosaic, says so and shows nothing). It
reads each sub once, a minute or two for a thousand subs, and keeps the result in `cache/snr/<target>.json` until
the subs or the stack change.

- **S/N** is the faint light (the parts of the target between 3 and 30 times the sky's noise) against the noise of
  the sky round it, measured on the stack's own pixels, binned to about 9″.
- **The nights:** each sub is set on the stack by its stars and the subs of a night are averaged plainly; how much of
  the faint light a night caught comes from how bright the stack's stars came out in it (its transparency: haze or
  dew on the window show here), its noise from its own sky.
- **Ahead:** S/N grows as t<sup>p</sup>. p is measured from how S/N grew within your nights (1/16, 1/4 and all of a
  night, hours-weighted); 0.5 is the ideal √t, less means some noise doesn't average away (often for want of
  dithering). The tiles and the dashed line use your p; the shaded band runs up to √t.
- **Nights on disk not in the stack** show as a hollow point: what stacking them in would give.
- *The nights, and how it is measured* folds out each night's sky (ADU/s above the camera's bias), transparency, S/N
  and growth, and whether the nights add up when stacked all together.

## Where the numbers come from

| Shown | Source |
| --- | --- |
| Frames, hours | File names: `Light_<object>_<exp>s_<filter>_<YYYYMMDD-HHMMSS>.fit` in `<object>_sub/` is one sub; `Stacked_<N>_…` in `<object>/` is an onboard stack of N subs. Hours = frames × exposure per sub. |
| Night | The file's local timestamp; anything before 09:00 (`night_cutoff_hour`) belongs to the previous evening. |
| Frame count per night | The larger of the subs on disk and what that night's onboard stacks hold. Saving again during a run writes a bigger stack, so a stack that grew no faster than subs could arrive continues the run; a smaller count or a long pause starts a new one. Sessions counted from stacks are marked `*`. |
| Location | `SITELAT`/`SITELONG` from up to 7 FITS headers spread over the night, majority vote (the scope's position lags at the start of a run and can jump mid-run), matched to the nearest site within `site_radius_km`. |
| Optics, filter | `TELESCOP` (serial number stripped; `CREATOR` when there is none) and `FILTER`; `WIDECAM` (Seestar) or `CAMERA` (Dwarf) marks the wide-angle camera, else a focal length under 50 mm. The scope's optics (lens size, focal length, pixel, sensor) come from its *telescope profile*: the Seestar S50, S50 Pro, S30 and S30 Pro and the Dwarf 3, Dwarf mini and Dwarf II are built in, and `config/telescopes.yaml` adds another or changes one (Settings lists the telescopes your files name and can add a profile for one it doesn't know). |
| Versions | Each night's largest onboard stack (`Stacked_*.jpg`), plus every image in `processed_dirs` whose name or folder contains the target's id (`M31_FINAL…`, `NGC_457_…`, `IC1805_…`), dated by file time. A processed image shows the frames, hours and nights of the stack it was made from (see *Stacks* below); only when no stack is known does it show "h · nights by then", what you had captured up to that date. Images with identical bytes are one version. |
| Moon (Sessions column) | Worked out offline with astropy for the middle of each session's window, its times read on the clock of `locations.yaml`'s `timezone`: how much of the Moon was lit and its phase, its distance in degrees from the target, and how long it was above the horizon at the session's site (or its GPS position). *not up* means it stayed below the horizon the whole time. A session with no times uses 23:00. |
| Moon, Sun | `Lunar_photo`, `Solar_video` …: photos counted as frames, no hours. |

| Sky position (Universe) | RA/Dec from `data/objects.json`; a target the catalog doesn't know uses the `RA`/`DEC` pointing the scope wrote into its FITS headers (direction only, no distance). Folders like `NGC 7331_sub_secondnight` count as `NGC 7331`. |

Image previews are cached in `cache/media/` by path, size and modification time; delete
the folder to rebuild them all. The server binds to 127.0.0.1 only.

**The target's picture (★).** Each target has one picture that stands for it: on its card in Targets, at the
top of its window, on its ring in the Universe view and in *Next to other telescopes*. It is the newest processed
image unless you pick another with the ☆ beside a version in the target's window (★ once picked; click it again
to go back to the newest). The pick is kept by file name in `config/heroes.yaml`, which you can also edit by hand
(then Rescan). When the ★ picture has no cards or videos yet while an older version has, a line at the top of the
window says so and offers *Make the same set…* (see *The same set again* in `docs/cards.md`).

**With or without the stars.** When `<image>_starless.jpg` sits beside the ★ picture, a switch over it reads
*Photo · Starless · Stars only*. *Stars only* is your own `<image>_starsonly.jpg` when you saved one; otherwise
PhotonLog makes it the first time you ask, as the photo minus the starless copy (`starsonly_photo` in
`photonlog/library/starlight.py`, kept in `cache/starcolour/`). Neither copy shows up as a version of its own.

**Turning a picture.** In the viewer, R (or the turn button) turns the picture a quarter turn clockwise, Shift+R the
other way; that only changes the view. On a processed version a **Keep turn** button then shows up: it turns the
file itself (its pixels, not just an EXIF flag, so the cards, the videos and the star tools all use it turned), and
the `<image>_starless` and `<image>_starsonly` copies beside it with it. The plate solve is turned along with it, so
nothing is solved again, and the page scans again to remake the previews. The untouched file is kept in
`data/unrotated/` before the first turn; every later turn starts from it (a JPEG is re-saved once, with its own
quality tables), and turning it back upright puts the original back as it was (`photonlog/library/rotate.py`).

**Comparing two images.** Open any processed version, onboard stack or photo in the viewer and press S (or the button
left of fullscreen): it becomes a **slider**. A chooser on each side, at the top, picks any image of the target
(*Processed*, *Onboard stacks*, *Photos*; the arrows between them swap the sides), so a Seestar stack can go against a
processing, or one processing against another. It starts with the open one against the processed version made just
before it; changing a side keeps your zoom and the divider where they were. The images of a target are rarely on the
same pixels (another stack, another crop, a turned frame), so the right one is moved onto the left one's pixels through
the sky, by their plate solves (`photonlog/library/vcompare.py`: a second or two, kept in `cache/survey/`, within half
a pixel). The black is where it doesn't reach. Only plate-solved images are offered: S and the button appear on a solved image once the target has
another solved one (*Solve all*, below), and the choosers list the solved ones. Zoom, drag and the S / side-by-side switch work
as in the sky-survey comparison below.

**Solve all.** So that any two can be lined up, every image wants a plate solve. After a Rescan brings new images, a
*Solve all (N)* button appears next to Rescan: it plate-solves them one after another in the background (Siril, a few
seconds each; `photonlog/library/solveall.py`), then scans again, and a line under the title says how many it solved. A
processed image is solved as its own *Solve* button does it; a stack or a photo only gets its solution in `data/solves/`.
Not offered: the Moon and the Sun (no sky position to start from), and an image Siril couldn't solve (remembered in
`cache/solve_failed.json` until the file changes). An onboard stack shows ◎ in the target window once it is solved.

## Stacks: what is in each processed image

Hours captured are not hours in an image: the wizard grades frames out, can't register some, and an image
may come from one night of three. The scan reads where each stack came from:

| Stack | Source |
| --- | --- |
| StackingWizard | `<stack>_receipts.txt`, next to the stack (in `Raw_Seestar`, a stacking set or `PROCESSED`): one `[ok]` line per frame on the canvas plus the anchor frame, one `[skip]` line per frame it could not register. Subs on disk in neither list were **graded out** by the mood. A run you stopped saves nothing and is ignored; a night split by exposure saves two stacks. |
| Siril | `<seq>_conversion.txt` (raw file → sequence number), `<seq>.seq` (selected or not) and the master `r_<seq>stacked.fit`'s `STACKCNT`. Inputs can be raw subs, the Seestar's onboard stacks (each counts its N frames) or another Siril stack (followed). Files of one folder with the same frame count and stacking line are one stack (`r_M33_stacked` and `M33_preAstroWizard`). Without a conversion file (`r_M33upd_stacked_*`), the frames are shared out over the subs captured by then and marked `~`. |

Integration is the sum of each used sub's exposure. The FITS `LIVETIME` is not used: StackingWizard writes
`NCOMBINE` × one exposure (NGC 281 667f says 1.85 h; its 160 × 20 s + 507 × 10 s are 2.30 h) and Siril counts an
onboard stack without `LIVETIME` as one exposure (the M31 final says 3,730 s for 640 frames).

**Which stack an image came from** (`photonlog/library/lineage.py`), in this order:

1. `config/versions.yaml`, by file name, edited by hand: only for an image whose name can't say it.
2. The file name: a stack's own name at its start (`M33_preAstroWizard_v2_labelled`), or `_304f` for the
   target's stack of 304 frames, `218f+304f` for two.
3. A guess: the target's newest stack saved before the image. The page marks it *guess*; name the file
   by the convention to settle it.

Each processed version in a target's window says which stack it came from (*from Siril 310*); the page
doesn't edit this, the file names do.

The target window lists the stacks (when, how, and per night the subs used of those on disk; a night a
stack left out completely is in red), and Sessions gets an *In stacks* column. `python -m photonlog stacks`
prints the same; `--csv FILE` adds one row per sub and StackingWizard stack with used / graded out / skipped
and the registration error.

**A stack you won't use** but want on record: move it with its receipt into a `rejected` folder (e.g.
`PROCESSED/M33/stacks/rejected/`) and write why in `<stack>_why.txt` beside them. The stack stays listed,
greyed, marked *rejected* with that text, and is never the *guess* for an image (a file name or
`versions.yaml` that names it still wins). The FITS can go; the receipt alone keeps the record.

## Stacking sets: stack some nights without moving files

The wizard stacks a whole folder. To stack chosen nights (NGC 7331's two nights sit in two folders), tick
them under Sessions in the target's window and press *Stacking set from the ticked nights*, or:

```bash
python -m photonlog stackset NGC7331 --nights 2026-09-11 2026-10-12
```

This makes `../STACKING/NGC 7331_2026-09-11+2026-10-12/` (`stacking_dir` in `config/library.yaml`) with
**hard links** to those subs: no extra disk space, `Raw_Seestar` untouched, and the wizard's cache, sketch,
stack and receipt land in the set's folder. The scan reads receipts there too. Hard links need the set on the
same drive as `Raw_Seestar`. `--exposure 20` keeps one sub length; `--dry-run` only lists.

Hard links don't work across drives, on disks formatted exFAT or FAT, or on most network shares (SMB).
`stacking_links` in `config/library.yaml` says what a set holds instead: `hard` (the default), `symlink` (links that
point at the subs, across drives too; Windows needs Developer Mode for them) or `copy` (copies of the subs: works
anywhere and takes their space).

**Afterwards:** move the stack and its receipt, together, to `PROCESSED` (Rescan finds them there), then remove
the set: *Remove* next to it in the target's window, or

```bash
python -m photonlog stackset --remove "NGC 7331_2026-09-11+2026-10-12"
```

Remove deletes only the files that are links to a sub still in `Raw_Seestar`, or copies of one with the same
bytes (checked file by file), and refuses while the set holds a stack (`.fits`) or a receipt. Anything else (the wizard's sketch, a cache left by
a crash) stays and is listed; the folder goes once it is empty. `python -m photonlog stackset --list` shows every
set with its nights. Explorer shows a set's folder at the full size of its subs, but it takes no extra space.

## Drives and network shares

Your folders can be on an external drive or a NAS. Two things keep a drive that isn't there from costing you
anything:

- **A scan never forgets a folder that went missing.** Each scan notes how many nights and images it found in each
  folder. If a folder that held some is missing or empty at the next scan (a drive unplugged, a share that didn't
  mount), the scan stops before changing anything, and says which folder: the page, its previews and the last
  scan stay as they were. Connect it and press Rescan. A folder you take out of Settings or point elsewhere isn't
  checked; to scan an emptied folder anyway, `python -m photonlog build --allow-missing`.
- **Stacking sets on a share:** set `stacking_links` to `symlink` or `copy` (above).

### Archiving nights you're done with

Your telescope's folder fills up. `archive_dir` in `config/library.yaml` is a second folder (a bigger drive, the
NAS) that older nights can move to, in the same folders; the scan reads both, so the page keeps every night, marked
*archived*. The signal-to-noise chart, asteroids, light curves, videos and cards read an archived night's subs where
they are, so the archive has to be connected for those; a stacking set needs the night brought back first. Settings
(section 6) archives the nights before a date, or:

```bash
python -m photonlog archive --before 2026-06-01 --dry-run   # what would go
python -m photonlog archive --before 2026-06-01             # --target "M 31", --nights …, --keep
python -m photonlog recall --target "M 31"                  # copy its archived nights back, to stack them again
python -m photonlog stores                                  # where each place is, free space, what's waiting
```

Nothing is ever deleted outright:

- Each file is copied to the archive under a temporary name, read back and compared with the original (SHA-256),
  and only then given its name. A file the archive already has is compared byte for byte; one that differs is left
  alone, both copies kept, and listed.
- Only then is the original put aside: moved into `.photonlog-trash` in your telescope's folder, which goes to the
  Recycle Bin or the Trash in one piece. On a network share (which neither covers: a file "deleted" there is gone)
  it stays in `.photonlog-trash` until `python -m photonlog stores --empty-trash`, which asks first.
- A night in a stacking set isn't archived until the set is removed. `--keep` copies and keeps the originals.
- Recall copies back and leaves the archive's copy; it warns about a file that isn't the one archived (changed or
  damaged in the archive since). `data/moves.csv` lists every file ingest, archive and recall copied, with its
  checksum.

Keep `cache/` on the computer itself: previews are read often, and a share is slower.

## Names that say which stack an image came from

```bash
python -m photonlog names
```

proposes `<ID>[_<Nickname>]_<stack>[_<variant>]_v<N>` for every processed image, e.g.
`NGC7331_SuperNova_304f_v1.jpg`, `M31_640f_v1_insta.jpeg`, `NGC281_PacmanNebula_667f_v1_starless.jpg`: your own
nickname kept, tool words (FINAL, AstroWizard, RC-Astro, improved, firstNight …) dropped, the stack from the
lineage above, the variant (`starless`, `labelled`, `zoomed`, `insta`, `orb` for the scrying-orb video) and
`vN` counting the processing rounds of that stack by date. Nothing changes until `--apply`, which renames a
JPG together with its TIFF and plate-solved copy, keeps `config/crops.yaml`, `config/versions.yaml` and
`data/solves/` in step, and logs every rename in `data/renames.csv`; `--undo` puts the last batch back.
Stacks, receipts and byte-identical copies are never renamed (copies are listed for you to delete).

## Moving a library to another computer

```bash
python -m photonlog import --from D:/PhotonLog --map "D:/Astro=/Volumes/Astro" --dry-run
```

brings another PhotonLog folder's library into this one, so nothing has to be solved, looked up or picked again:
its settings (`config/*.yaml`), plate solutions (`data/solves/`), card sessions, made cards and videos (`output/`)
and caches (`cache/`; `--no-media` leaves the previews, which the next scan makes again). Every file it replaces is
first copied to `backups/import-<time>/`. `library.yaml` is merged rather than replaced: this install's file
(its comments, and settings a newer PhotonLog added) with the other library's values, and its own telescope,
filter and target names added to this one's. Stacking sets are not copied: their hard links don't survive a copy, so
make them again in a target's Sessions.

The library keeps the paths it was given (its folders in `library.yaml`, each plate solution's image, the frames in
`config/crops.yaml`, the card sessions' photos). `--map "FROM=TO"`, once per folder, adds to `path_map` in
`library.yaml`, which translates them whenever they are read:

```yaml
path_map:
  - from: "D:/Astro"
    to: /Volumes/Astro
  - from: "//DS924/astro"
    to: /mnt/astro
```

The longest `from` a path starts with wins; backslashes count as slashes, and a drive letter or share is matched
without regard to case. The same library can then be opened from Windows and from a Mac or a Linux server. Empty
(the default): paths are used as they are. Run it with `--dry-run` first: it lists, by folder, every stored path
that still leads nowhere, and names that differ from the files on disk only in upper/lower case (Windows doesn't
mind, Linux does). Then `python -m photonlog build`.

## Plate solving: extra targets cut out of a frame

One frame often holds more than one target: the NGC 7331 frame also has Stephan's Quintet, NGC 7335,
NGC 7343 and more. **Explore** (under the target's ★ picture, on any processed version, or the **Explore** tab)
finds them. Its side panel has four tabs: *Objects* (this section), *Stars* ([Star distances](#star-distances),
the HR diagram, *Look in 3D*), *Time machine* and *Asteroids*; each says what it needs first.

1. Pick one of the target's processed images and press **Solve with Siril**. The installed `siril-cli`
   matches its stars against the online NOMAD catalogue (a few seconds; it runs with a private copy of
   your Siril settings, so the Siril window's defaults don't change; it tries the default telescope's focal
   length first, then each other profile's). The first image you solve becomes
   the target's **frame**: the one crops are cut from.
2. Every object of Siril's annotation catalogues (Messier, NGC, IC, Sh2, LDN) and `data/objects.json`
   inside the frame is listed, with a type and distance from SIMBAD (asked once per object, cached in
   `data/solves/_simbad.json`). Set each to **Show** (a card and Universe ring of its own), **Hidden**
   (the default for anything with a size) or **Ignore** (the default without one: mostly single stars
   with an NGC number). Tick several and *Make one target* to show them as one, e.g. Stephan's Quintet
   from NGC 7317, 7318A, 7318B, 7319 and 7320.
   By each name is a small picture of its crop, cut from the image on show by the same square as on the
   photo; a click opens it in the viewer, where zooming in shows every pixel and zooming out the frame round it.

   Below them, folded, are the **faint galaxies**: the ones only SIMBAD knows (UGC, PGC, Zwicky's list…),
   asked once per frame and kept in its solution. Only those at least 40 px wide in the picture are
   listed (`FAINT_MIN_PX` in `photonlog/library/platesolve.py`), groups and clusters of galaxies never,
   so a frame doesn't fill up with smudges; a drizzled frame (1.1″ per pixel) lets in galaxies half as
   wide as an undrizzled one. They're **Ignore** until you pick one, and their circles only show while
   the group is open. Picking Show or Hidden takes one out of the group like any other object.
3. **Save** writes `config/crops.yaml` and rescans. Shown targets SIMBAD knows are added to
   `data/objects.json` (a group under its own catalog id, Stephan's Quintet as HCG 92 at 284 Mly).

A crop is a square around the object's catalogue circle (around all of a group's circles) with sky
around it, at least 3′ wide. Cards and rings show only the crop; *Full frame* (in the target's window,
the lightbox and the Universe panel) shows the whole image with the crop outlined. Shown crops are also
saved at full resolution in `output/crops/` for the cards.

| Shown | Source |
| --- | --- |
| Hours, nights of a crop | Its frame target's, for display only. Totals, the chart, the timeline, the stats and the Universe replay add up sessions, which stay with the frame's target: Stephan's Quintet doesn't add a single hour. |
| Hidden objects | Only in the Universe view, with the layer *All plate-solved objects* on. |
| Choices | `config/crops.yaml`, by catalog id. Solve a better image and *Use as frame*: every crop is cut again from it. |
| Solutions | `data/solves/<image>.json`: the WCS Siril found, plus the file's size and date (a re-saved image asks to be solved again). |

From the command line, `python -m photonlog solve IMAGE [--target NGC7331] [--pixel-size 1.45]` solves an
image, lists what is in it and writes an annotated preview to `output/platesolve/`. Siril is found on the
PATH or in its usual install folder; set `siril_cli` in `config/library.yaml` otherwise. The Universe
view zooms out as far as your farthest target needs, with distance spheres up to 1 billion ly.

### Star distances

Under the objects of a solved image, **Show the stars' distances** finds every star in it with Siril's
`findstar` (it fits each one's profile: the honest count, 14,026 in NGC 281) and matches each to ESA's Gaia DR4
star within 2.5 px of it (the brightest, if several), with the distance Gaia's GSP-Phot worked out from its
spectrum (else from its parallax, where that is measured well), its colour and the dust GSP-Phot found in front of it (asked of the Gaia service at ARI
Heidelberg, down to G 18). Then:

- **On the photo** (a tick to switch it off): each measured star a dot in its own colour, from Gaia's BP−RP as on
  the HR diagram below (grey for the few without one), the same dots as the HR diagram's and the HR card's (about
  3.6 px across, 0.62 opaque); the nearest and the farthest tagged. *Colour of the dots* switches them to their
  distance instead: warm for the near ones (100 light-years), white at about 1,800, blue for the far ones
  (30,000). The colour scale is stronger than an eye would see the stars (deep blue to orange-red), so the hot
  and the cool ones stay apart for a colour-blind eye. Hover a dot for its distance; click it to find its row.
- **The numbers:** how many have a distance ("13,263 of the 14,026 stars Siril found"), the nearest, the median
  and the farthest (the 99th percentile's, so one bad parallax doesn't speak for all), and a histogram of their
  distances on a log scale, its bars coloured by distance.
- **How deep the photo goes:** Siril's brightness of every star it found, put on Gaia's scale by the matched
  ones, and the faint end of it ("about magnitude 16.8, 13,183× fainter than the eye can see on a dark night").
- **The HR diagram:** each star by Gaia's colour (BP−RP, hot and blue on the left, cool and red on the right)
  and its true brightness (the absolute magnitude from its distance, against the Sun's ☉), both corrected for the
  dust in front of it where Gaia measured that; the dots in the stars' own colours. The main sequence, the red
  giants and (in a field near enough) the white dwarfs show; in the Milky Way's dust (IC 1805) a smear of
  reddened stars stays to the right of the main sequence, where Gaia's correction falls short.
- **The table:** nearest, farthest or brightest first, 100 at a time, each with its distance, its Gaia magnitude
  and when its light left ("left in 1908", "left 6,800 years ago"). Hover a row, a dot on the photo or a dot on
  the HR diagram to light the same star in all three.
- **The loupe:** the star you point at (a dot on the photo or the HR diagram, or a row) shown in the original
  full-size photo, 48 of its pixels across at 220 px (about 4.6× larger), its own pixels with no dot or ring on
  them, and under it its distance, when its light left, its colour (in words and BP−RP, with its dot) and its
  Gaia magnitude. It sits in the black margin of the stage beside a portrait photo, level with the star; when the
  photo fills the stage (a landscape image, or zoomed in) it goes to the stage's corner farthest from the star.
  The full-size photo is the one the Cards panel uses, loaded once on the first hover.
- **One colour at a time** (with a starless copy beside the image, `<image>_starless.jpg`): *All*, *Blue*,
  *White*, *Yellow*, *Orange*, *Red* under the photo. A colour shows only its own stars, each with its own light
  over the starless copy, and dims the rest on the HR diagram. The bands are Gaia's BP−RP corrected for dust
  (about 15,000 K, 8,000 K, 6,000 K like the Sun, 4,500 K and 3,500 K; `BANDS` in
  `photonlog/library/starlight.py`): the photo minus its starless copy is cut into patches of light, and each
  patch goes to the Gaia star in it. The same split lights the stars one by one in the HR video.
  Once the time machine (below) has found a star cluster here, a gold *Cluster* joins the row: only the cluster's
  stars on the photo, the field's dimmed on the HR diagram, so it says what kinds of star the cluster holds (a
  globular's giant branch and horizontal branch, an open cluster's main sequence).
- **Look in 3D** (with a starless copy): the photo's own stars in a scene you turn by hand, over the whole window.
  Each star is cut out of the photo with its own light, as for the 3D fly-in video, and hangs at its distance from
  Gaia (to scale for the Milky Way; for a galaxy's field squeezed on a log scale in front of it, as in the video);
  the photo less those stars is a flat picture behind them at the target's distance, turning with them. From the
  front it is your photo exactly. Drag to turn, scroll or pinch to come closer; *Back to the photo* (or a
  double-click) flies back to the front, Esc closes it. A colour or *Cluster* picked above the photo comes
  along: only those stars in 3D (a cluster's then hangs alone at its distance, spread a little by Gaia's errors).
  Turned, the photo's sky fades away (its nebula or galaxy floats there, a light grid where the photo is) and a
  ruler comes in along the bottom edge of the field, from the Earth past the target: a tick every round distance
  (5,000, 10,000 … light-years to scale; 100, 1,000, 10,000 … on a galaxy's squeezed log scale). From the front
  both are hidden, so the view is still exactly the photo. Two switches in the bottom right corner, *Nebula or
  galaxy* and *Light-year ruler*, take either away (kept for the next time, in this browser). When Plate solving
  found other galaxies with a distance in the photo, a third, *Galaxies to scale*, slides everything to its true
  distance: each of those galaxies is cut out of the photo behind as a soft disc and goes to its own place (NGC
  7331's neighbours out to 392 million light-years); when the target is a galaxy itself, the photo is cut down to
  its disc the same way (soft edge, no grey sheet or grid round it). The holes the galaxies leave behind are made up
  from the photo just round each one as they slide away, so no black discs are left. The ruler turns to millions of light-years, and the Milky
  Way's stars, a few thousand light-years off, shrink into a dot at the Earth. From the front it is still the photo. A star is never drawn smaller than in the photo, so the
  near ones, a sliver of a cone from the side, stay visible. Made once per image (a few seconds) and kept in
  `cache/stars3d/`; the code is `photonlog/library/stars3d.py` and `photonlog/web/static/stars3d.js`.

It takes up to a minute the first time (Siril, then Gaia for the field), then it is instant: kept in
`cache/stardist/` (and Gaia's answer in `cache/gaia/`, which the 3D fly-in video shares). Stars on the brightest
parts of a nebula are partly missed by findstar, and the faintest ones have no Gaia distance; parallaxes past
about 10,000 ly carry errors of 20% and more. The code is `photonlog/library/stardist.py` and `gaia.py`; the
card *The stars in this photo* tells the same (see `docs/cards.md`).

### Time machine

Under the star distances, **Open the time machine** sets the same stars moving as Gaia measured them. Gaia gives
each star its proper motion (how fast it drifts east and north across the sky, in thousandths of an arcsecond a
year), so where it was or will be in N years is a straight step from where it is now, carried into the photo's
own pixels by the plate solve. Straight lines are fine for the time shown: a star takes a couple of hundred million
years to go round the Galaxy.

- **The years:** ▶ *Play* runs them forward; the slider goes forward or back as far as twice the image's span,
  and *Today* goes back to now. The span is what moves a cluster about a third of the photo past the field's stars
  (without a cluster, what moves the field's typical star 4% of the photo), rounded to 2,000, 5,000 … 500,000
  years. The stars are dots with short trails (a tick turns them off) over the starless copy.
- **Who travels together:** the stars of a cluster were born together and still move together. SIMBAD is asked
  which star clusters lie in the field and how each moves (from the Gaia studies of them); the members are the
  photo's stars close to that motion, at about the cluster's distance and within 1.5× its radius on the sky
  (`photonlog/library/motion.py`). They are gold on the photo, the rest a cool grey. Fewer than 12, or a clump no
  denser than the field round it, is not a cluster: then each star goes its own way in its own colour.
- **Sky fixed / With the cluster:** the view either stays put and the cluster drifts across it, or travels with
  the cluster and the other stars slide past behind it.
- **The diagram of motions:** each star by how fast it drifts east (across) and north (up). A cluster's stars
  make a tight clump in the loose cloud of the field's, ringed and named.

The summary says how many stars travel together and how far away the cluster is, and how soon the fastest star
would cross the whole photo. Only the stars move: Gaia can't follow a nebula's gas or a galaxy's own stars, so
those stay put. Nothing is saved; the clusters SIMBAD knows are kept per image in `cache/motion/`. The *Time
machine* video tells the same (see `docs/cards.md`). *Motions ESA/Gaia/DPAC*, and *the cluster from SIMBAD* when
there is one.

### Asteroids

The stack keeps what stands still, so an asteroid that crossed the field while the subs were taken is at most a
faint streak in the photo. **Look for asteroids** (under the time machine) finds the known ones, night by night,
for the nights of the stacks the image came from:

1. IMCCE's SkyBoT says which known asteroids and comets were inside the plate-solved field at the night's first,
   middle and last sub, with their predicted brightness, motion and distance. Those brighter than magnitude 18
   (about the faintest a night's Seestar stack shows, `MAG_LIMIT`) get their size from IMCCE's ssoCard.
2. Your subs are read from `Raw_Seestar`. Each sub's stars are matched to Gaia's, so every sub gets its own map of
   the sky (the S50 Pro is alt-az: its field turns through the night), and the subs are added up twice round each
   body's predicted track: once on the stars (the body smears into a streak) and once following its motion (the
   stars smear, the body piles up into a point). A point where IMCCE says it should be confirms it.

It takes about 2 minutes a night, in the background with a progress bar (one target at a time; another waits), and
is instant afterwards. Each body is listed with what it is (main-belt, near-Earth, Jupiter Trojan, comet …), its
size, how far it was, its magnitude and the hours you caught it. **Seen in your subs** (signal at least 8× the
noise), **Faint in your subs** (5× to 8×: worth a look), **Not visible** or *Too few subs to tell*. Hover a row for
the details: how fast it moved, the magnitude predicted and the one your subs measured, how many minutes its light
took to reach you. *On the photo* draws the way each one went from its first sub to its last, a ring where it ended
and its name; untick it to look for its streak underneath.

Kept in `cache/asteroids/<target>_<night>.json` (any image of that target and night reuses it; a night with nothing
bright is marked as checked). Once one is seen, the Video tab offers the *Asteroid* video, and *See their orbits in the Solar System* opens the [Solar System view](#solar-system-view) on it. Credit: positions and
sizes IMCCE SkyBoT / SsODNet, stars ESA/Gaia/DPAC. The code is `photonlog/library/asteroids.py`.

### Variable stars

The stack averages the night, so a star that got brighter or fainter while you took the subs looks like any other in
the photo. **Look for variable stars** (the *Variables* tab) measures every star in every sub, for every night of the
target whose subs are still in `Raw_Seestar`:

1. Each sub is matched to Gaia's stars, as for the asteroids (its own map of the sky), and every Gaia star down to
   G 15.5 is measured in a small circle round where it is, less the sky around it (a wider circle for stars brighter
   than G 12.5).
2. A sub has no brightness scale of its own (thin cloud, the air thickening as the target sinks, the darker corners
   of a frame without flats), so each sub is put on Gaia's: a few hundred steady stars fix a smooth surface over the
   frame and a colour term. What that can't follow is taken out twice more: the frame's own pattern, made from where
   every steady star was through the night (a flat made of the stars), and what each star's nearest steady stars did
   together. Subs under cloud are left out.
3. The curves are read in five-minute bins (a single sub is rough: 0.04 mag for a bright star). A star **changed**
   when its curve wanders several times more than those of stars as bright, smoothly (one bin after the next, not
   noise), or when its nights differ by far more than theirs do.

A star isn't believed where the stars around it are restless too (the place, not the star: cloud, the frame's edge),
when it was in the frame for only part of the night, when a neighbour puts light in its circle or in the ring the sky
is read from (every Gaia source down to G 18 counts), or when it is too faint for its night. What is known comes from
the AAVSO's International Variable Star Index (VSX, asked of VizieR; the Harvard mirror answers when CDS is down) and
Gaia's own variability flag: a listed star needs less evidence, since the index says where to look, but not when it
moves several times more than the index says it does.

It takes about 3 minutes a night in the background (one target at a time), then instant. The tab says how many of the
field's known variables your subs show changing; each star is a row with what it is (eclipsing binary, RR Lyrae,
red giant …), how much it changed, its brightness, how often it repeats when the index knows, and a small curve of
its nights side by side. Click a row for the full curve under it: brighter is up, a dot per five minutes, and a grey
bar for how much a steady star as bright wanders. The stars are ringed on the photo while the tab is open. A star no
catalogue lists has a dashed ring: a candidate to look at again on another night, not a discovery.

On the four fields measured so far (11 nights) it saw 19 known variables change and one unlisted candidate. It misses
small changes: a few hundredths of a magnitude within a night, and stars in crowded fields (in a Milky Way field like
NGC 457 only about one star in nine is alone enough to judge).

Kept in `cache/lightcurves/`: `<target>_<night>_raw.npz` (every star's light in every sub as measured: the slow part,
about 20 MB a night), `<target>_<night>.npz` (on Gaia's scale), `gaia_<image>.json` (the field's Gaia sources),
`vsx_<image>.json` and `<target>.json` (what the page reads). Credit: known variables AAVSO VSX (Watson et al. 2006)
via VizieR (CDS), stars ESA/Gaia/DPAC. The code is `photonlog/library/lightcurves.py`.

### Next to other telescopes

A target with a plate-solved processed image shows it beside other telescopes' pictures of exactly the
same field (*Next to other telescopes*, under the versions): the target's picture (★) when it is solved,
else the newest solved image, or for a crop its own cut.
CDS's [hips2fits](https://alasky.cds.unistra.fr/hips-image-services/hips2fits) cuts each of them to the
plate solve's WCS, so they share centre, scale and rotation and line up star for star (only the solve's
linear part is used; the SIP distortion terms move a star by about a pixel of the cutout at most). The
viewer opens them all side by side (or one above the other, whichever shows them bigger), each fitted to
its pane, with one zoom: the wheel, a double click or a drag in any of them does the same in all, so you look
round them together. Your photo swaps to its full resolution as you zoom in. The close-up row opens as its
own pair, fitted to the piece; zooming out from there shows the rest of your photo round it, while Hubble's or
Webb's piece stays a patch in the dark.

The button left of fullscreen (or S) turns them into a **slider**: your photo and one other in the same
place, the other uncovered right of a divider you drag across. With three pictures, the buttons at the top
choose which one goes against yours. Zoom and drag work the same in both.

**The sky survey**, always there, depends on the field's size:

- a whole frame (wider than 30′): DSS2 in colour, the Palomar and UK Schmidt plates. On a wide field
  Pan-STARRS's colour images turn blue and harsh and break up round bright stars (the Pleiades come out
  in diamonds and white blocks, in Pan-STARRS's own images at every zoom), while DSS2 keeps the nebulosity.
- a crop: Pan-STARRS1 in colour, the sharpest of them on a small field (DSS2 is soft and burns the cores
  out). DSS2 where the field reaches south of −29.5°, which Pan-STARRS doesn't cover.

Cutouts are at most 1600 px on the long side and no finer than 0.5″ a pixel, fetched on the first look (a
few seconds) and kept in `cache/survey/`; a new export of the image fetches them again.

**Hubble or Webb** come as a third picture when one covers enough of the field. They only observed small
patches of sky, so it is the small crops of far galaxies that get one (Stephan's Quintet, NGC 604 in M33).
In order, the first that fits:

| Source | HiPS at CDS | Shown when it covers |
| --- | --- | --- |
| Webb, the object's own press composite | `CDS/P/JWST/<object>/NIRCam…` | 30 % of the field |
| Webb outreach images, all in one layer | `CDS/P/JWST/EPO` | 30 % |
| Hubble outreach images | `CDS/P/HST/EPO` | 30 % |
| PHAT, Hubble's survey of Andromeda's disc | `CDS/P/HST/PHAT/color` | 30 % |

Hubble's archive mosaic (`CDS/P/HST/color`, every observation stitched together) is left out: its seams,
squares and odd colours spoil the comparison.

**The close-up.** A whole frame almost never has Hubble or Webb across it, but its own target often has
some: then a row of its own, *What Hubble saw of NGC 7331*, shows their piece next to the same piece of your
photo. The piece is where they have data round the target's centre (within a quarter of its size), with a
little sky round it, and their data must fill at least 15 % of it (not a few scraps far apart). Today that
is NGC 7331's core, M13's core, M33, NGC 2419, NGC 281's pillars and PHAT's strip of M31.

CDS's MocServer says which of them reach a field before anything is downloaded; the first look takes
10 to 30 s, and the answer (a picture, a close-up, or none) is kept in `cache/survey/<…>_deep.json`. Where
there is no data the picture is black sky.

**Mirrored press photos.** The outreach layers place each press photo by the sky coordinates it was
published with, and a few were published mirrored: in NGC 281 the big Bok globule came out back to front
beside a piece that was right. So each original image's piece (its outline, from the HiPS's index) is checked
against your photo by the shapes they share (nebulae, dust lanes; the colours differ too much). A piece that
follows your photo poorly as placed (correlation under 0.5) is tried mirrored at every turn and slide; when it
fits well that way (at least 0.75, and 0.3 better), the same sky is fetched again through that turn and put in
the right way round, under the pieces that were right. The caption says so (*… is mirrored at CDS, shown the
right way round*). Only mirroring is put back: a piece of two photos, one right and one not, can also fit
somewhat turned by chance. Without the index's outlines a mixed piece is left as it is. The check takes
about 15 s more on the first look, and only for a piece that fits poorly.

Each source keeps its credit line and its terms (`Source` in `photonlog/library/survey.py`); the page shows
them on hovering the caption, and the viewer under the picture. They are here to learn from: a card or a
post with one of them must carry that credit. NASA images are public domain (no implied endorsement),
ESA/Hubble and ESA/Webb ones CC BY 4.0, DSS non-commercial only.

Under the credit the viewer has two links, opening in a new tab:

- **The original image.** Hubble's outreach HiPS keeps an index of the press photos behind each patch of
  sky (its `HpxFinder`, read at the picture's centre), so the link goes to that photo's own page on
  esahubble.org, with its story, the full-resolution file and its exact credit: NGC 2419 is `potw1908a`,
  NGC 7331's core `potw1805a`. PHAT links to its release (`heic1502a`); Webb's composite of Stephan's
  Quintet to NASA's first-images page; Webb's other outreach images keep no index, so a search for the
  target on esawebb.org.
- **Explore in ESASky**, ESA's sky viewer, on the same field with that telescope's layer: Hubble's ACS or
  Webb's NIRCam archive (ESASky has no outreach layers: these are the raw observations), DSS2 or
  Pan-STARRS for the survey.

## Universe view

**Universe** (top right, or <http://127.0.0.1:8765/universe.html>) puts every target you have
photographed, and the ones you want to, around the Sun in 3-D. It doesn't depend on date or place: the
frame is galactic, with the Milky Way's disc as the horizontal plane and north galactic pole up, the
same as the Galactic Position cards. One zoom carries you through:

| Stop | What you see |
| --- | --- |
| **Sky** | You stand at the Sun inside the sky globe: drag to look around, scroll to narrow the field. Targets sit where they are on the sky, with constellations, the Milky Way band and the galactic grid. |
| **Globe** | The same sphere from outside, an arrow from the Sun to every target. Directions only. |
| *(scrolling out)* | The camera keeps pulling back, so the globe shrinks and fades, while each target slides along its arrow to its true distance. |
| **Universe** | True linear scale. Zooming out moves the centre from the Sun to the Galactic Center (the whole Milky Way, schematic spiral arms) to the Local Group (M31, M33) and beyond (NGC 7331). Distances from the Sun are see-through spheres (10 ly … 100 Mly): a target on a shell is that far away, whatever its direction. The rings around the Galactic Center stay flat, since they measure the disc. Each target in the Milky Way has a thin line straight down to the disc's plane, ending in a small circle: short for the Pleiades, which lie in the disc, long for M13 up in the halo. The Earth's sky stays with you: each distance sphere also carries the celestial equator, dashed as on the globe (62.9° from the sphere's galactic circle), and a dashed line from the Sun points to the north celestial pole, drawn at the size of the view since it is a direction only. Once the Milky Way, and later the Local Group, fits in a few pixels, its targets fold into one label. Targets off screen get a chip on the edge pointing their way. |

Rings become your photos where there is room for them; hover or click one for the full card (hours,
nights, versions, when its light left), double-click to fly there, Esc to come back. Clicking the Sun
steps inside the sky from the globe, or zooms in to the Sun's neighbourhood at true scale. The bar at the
bottom is a distance ladder: your targets as dots by distance, the marker shows the current scale,
and clicking it zooms to that scale.

- **Wishlist**: click any catalog object (faint dots) and *Add to wishlist*; it gets a dashed teal
  ring and arrow. The list is `config/wishlist.yaml` (catalog ids, with an optional note), editable
  by hand too.
- **Online lookup**: type any name in the search box and pick *Look up online*. CDS Sesame/SIMBAD give
  the position, type and a distance (median of SIMBAD's distance measurements, else parallax, else
  redshift for galaxies). Adding it to the wishlist appends it to `data/objects.json`, so the cards
  and the scan know it too. With no distance on record you can type one in.
- **Replay** (▶): your targets appear one by one in the order you first imaged them.
- **Export** (⤓): saves the current view as a 1080 × 1350 PNG and a 2× version in
  `output/universe/`, rendered by headless Chromium (Playwright, as for the cards).
- **Layers**: photos, arrows, wishlist, catalog, labels, Milky Way, constellations, grid and rings, celestial equator and pole.
- **Today 22:00** (on the Sky stop, under the top bar): the sky turned the way it looks from your observing site at
  22:00 tonight, with the horizon, the compass points and the ground dimmed; the date box, the arrows and the
  slider pick any other day of the year at 22:00, and a line reads out the Sun and the Moon. *Free sky* goes back
  to north-up.
- **When it is up** (in a target's panel): its altitude through one night from one of your sites, tonight's to
  start with (the site you last shot it from): twilight shaded, compass points, the Moon, and the site's lowest
  useful altitude (`min_alt` in `config/locations.yaml`, 30° unless set). One line reads it out: when it peaks and
  how high, how many hours it is dark and above the limit, how many of them moon-free, the Moon. Above it, a strip
  of the whole year: the dark hours above the limit night by night, the best night (most moon-free hours) and the
  season; click a day for its night. On a night you shot it, a tick per sub, coloured by how that night's main
  StackingWizard stack used it (used, graded out, skipped). A target that never clears the limit is planned by the
  horizon instead. Computed in the page (`photonlog/web/static/nightsky.js`: a few arcminutes for the target and the
  Sun, a degree for the Moon; the cards use astropy for the same curves).

Keys: `1` `2` `3` for the stops, `+`/`-` to zoom, arrows to turn, `/` to search, Esc to go back.
On first start the server downloads three.js r170 (MIT) and sky data from
[d3-celestial](https://github.com/ofrohn/d3-celestial) (BSD-3: stars to magnitude 6, constellations,
the Milky Way's outline) into `photonlog/web/static/vendor/` (`python -m photonlog.web.assets --force` fetches
them again). The spiral arms are a schematic log-spiral model placed after the arm radii at the Sun's
azimuth in Reid et al. (2019), not a map.

**Cosmic web** (a layer, off by default: tick it under Layers): past about 50 million ly across, about 43,000 galaxies of the 2MASS
Redshift Survey (2MRS; Huchra et al. 2012, ApJS 199, 26) sit at their real positions behind your targets: the
Virgo and Coma clusters, the filaments and voids, and the empty band of the Zone of Avoidance along the Milky Way's
disc. Distance is the redshift over H₀ = 70 km/s/Mpc, so nothing is drawn nearer than ~47 million ly (there the
galaxy's own motion swamps the redshift), and brighter galaxies (in K) are bigger and brighter. The Virgo and Coma
members are put at their clusters' distances (16.5 and 99 Mpc), otherwise their redshift scatter stretches them
into rays pointing at you. It comes from VizieR, via the Harvard mirror first (`photonlog/web/assets.py` →
`vendor/cosmicweb.json`, about 0.9 MB, fetched once with the other files); without it the page works as before.
Credit: 2MRS, Huchra et al. 2012, via VizieR (CDS); an exported image that shows the backdrop prints that line at
the bottom.

## Solar System view

**Solar System** (top right, or <http://127.0.0.1:8765/solar.html>) shows every asteroid looked for in your subs
(see *Asteroids* above) on its real orbit, among the planets and the real main belt, on any date. It is also the
Universe view's fourth tab, **Solar** (Sky · Globe · Universe · Solar): the same view in the page under the tab bar,
the Universe's own controls stepping aside until another tab brings it back.

- **Your asteroids** (the panel): the ones your subs showed, in gold; click one (or its name in the scene) for the
  piece of your photo it crossed with its way drawn on it, what it is (spectral type: stony, carbon-rich …), how far
  it was from you and from the Sun that night, how long its light took against your target's, its size, how long
  its year and its day last, and the magnitude your subs measured. *Follow it* keeps the camera on it as time runs.
  When the Video tab has made its *Asteroid* video (the image's clearest asteroid, on that night), **▶ Its video**
  on the photo plays it there in the panel, in English or Español (the one last picked, kept in the browser);
  *Back to the photo* puts the photo back.
- **Also in your photos** (under your asteroids): the Sun, the Moon and the planets you shot, found by the target's
  name (Sun or Solar, Moon or Lunar, a planet's name). In the scene the planet's own label is ringed in gold, the Sun's
  label sits under its glow and the Moon's just under the Earth. Click one for your picture of it (a planet: the middle
  of the photo, where the scope pointed, ringed), how far it was from you that night and how long its light took, and
  its size, year, day and tilt. The Moon's panel draws why it looked as it did: the Sun, the Earth and the Moon on its
  orbit that night seen from above, its phase and how much of it was lit (its place from Meeus' *Astronomical
  Algorithms*, the main terms: good to a few hundred km). Each picture's moment is the time in its file name (the
  Seestar's, local), else its night's first sub.
- **The nights** (under the date): a chip per night that caught one, or that you shot the Sun, the Moon or a planet
  (a line of sight runs from the Earth to it that night). On that night a line runs from the Earth through
  the asteroid and on to your target, light-years behind it, with a ring where the asteroid was: it sat on that line
  of sight, which is why it is in your subs.
- **Time**: ▶ lets the date run (1, 10 or 60 days a second), the slider picks any date, *Today* comes back.
- **Inner · Belt · Planets** frame the Sun to Mars, the belt out to Jupiter, or all eight planets; drag to turn,
  scroll (or pinch) to zoom, a double click centres the Sun again.
- **Layers**: the main belt, the planets' orbits, the names of the biggest asteroids, and *Too faint to see*: the
  bodies IMCCE placed in your field on those nights that were too faint for the subs (dashed).

Where everything is comes from Kepler's equation, worked out in the page (`photonlog/web/static/solar.js`) from
osculating elements (J2000 ecliptic): for each asteroid NASA/JPL's Small-Body Database, asked once and kept in
`cache/orbits/<number>.json`; for the main belt every asteroid closer than 6 AU and brighter than H 14 (about
25,000: the belt with its Kirkwood gaps, the Hildas and Jupiter's Trojans), from JPL's SBDB Query API once, in
`cache/orbits/belt.json`; for the planets JPL's approximate elements (Standish), written into the page. Checked
against IMCCE: on every capture night the place worked out in the page is within 0.6′ of IMCCE's and the distance
within 0.0002 AU. Credit: orbits NASA/JPL Small-Body Database, asteroids found with IMCCE SkyBoT, planets JPL
approximate elements. The code is `photonlog/library/orbits.py` (the server's `/api/solar`) and
`photonlog/web/static/solar.*`.
