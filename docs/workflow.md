# Organising your files

PhotonLog has nothing to fill in: it reads your folders and works everything out from file names. This page
says how to keep the folders so it can. What it does with them is in [library.md](library.md). The **Guide**
button in PhotonLog's top bar walks through the same steps, with a name builder.

## What PhotonLog reads

| Folder | Set in Settings as | What it finds there |
| --- | --- | --- |
| The folder you copy off the scope (`Raw_Seestar` or a Dwarf's `Astronomy`, say) | *Your telescope's folder* | the nights, targets, subs and hours; the GPS position of each night (a Seestar's); the scope's own stacks |
| Your processed images (`PROCESSED`, say) | *Your processed images* | your finished pictures, and the stacks they came from |

A Dwarf's folder works the same way, with one `DWARF_RAW_…` folder per run: copy them as they are.

Keep the Seestar's folder **as the scope wrote it**: copy each night's `<target>` and `<target>_sub` folders
into it without renaming anything. A target seen on several nights keeps one `<target>_sub` folder: copy the
new subs into it. The time in each sub's name already tells the nights apart (anything before 09:00 counts as
the night before).

### Copying a night off the scope for you

`python -m photonlog ingest` does that copy. Tell it where the scope's folder shows up on your computer, in
`config/library.yaml`:

```yaml
sources:
  - name: Seestar
    paths:                              # tried in order: the first that is there is used
      - "/Volumes/Seestar/MyWorks"      # over USB (Windows: "E:/MyWorks")
      - "/Volumes/Seestar share/MyWorks"  # its Wi-Fi share, mounted
```

```bash
python -m photonlog stores              # is the scope connected, how much is new, free space
python -m photonlog ingest --dry-run    # what would be copied, night by night
python -m photonlog ingest              # copy it (--since 2026-11-01, --target "M 31": only those)
```

It copies what the scan reads (subs, the scope's stacks, photos and videos, and their thumbnails; a Dwarf's run
folders whole) into your telescope's folder, in the same folders as on the scope, and only what isn't there yet.
Each file is read back and checked against the scope's (SHA-256) before it gets its name, so a copy cut short by a
dropped Wi-Fi or a pulled cable is never mistaken for a whole file: run it again and it carries on. It never
writes to the scope or deletes anything; clear the scope yourself once you're happy. Every file copied is listed,
with its checksum, in `data/moves.csv`. `--from FOLDER` copies from a folder not in `sources`.

### Subs you kept some other way

Subs that were renamed, sorted into folders by date, or all copied into one place aren't where the scan looks.
**Settings → Copying off the scope → Loose files** (or `python -m photonlog sort`) copies them in, sorted the way the
scope sorts them:

```bash
python -m photonlog sort --from ~/Astro/old-subs --dry-run    # what would go where
python -m photonlog sort --from ~/Astro/old-subs              # copy them in
```

Every folder under the one given is looked through. A file still named as the scope named it keeps its name and
goes to its target's folder. Any other FITS file is placed by its header (OBJECT, DATE-OBS, EXPTIME, FILTER,
STACKCNT), which the Seestar writes whatever the file is called, and most capture programs do too, and given the
name the Seestar would have given it. Its `.jpg` and thumbnail, if they have the same name, go along. The header's
time is UTC and the scope's names are in local time, so nights are counted in this computer's time zone: for nights
shot while travelling, give theirs (`--tz Europe/Madrid`, or the box beside it in Settings). Dwarf subs taken out
of their run folder go back into one, though the run's own stack count (its `shotsInfo.json`) is lost.

It only copies: the folder is left as it is, for you to delete once you're happy. Each copy is checked as ingest's
are and logged in `data/moves.csv`. Files you already have are skipped, even renamed (they're compared byte for
byte with the scope's file from the same minutes). What Siril, GraXpert or another program worked on (its `process`
folder, a finished stack) isn't taken for a sub, though its header still names the target. Calibration frames (dark, flat, bias), a `.jpg` alone and
renamed (no header to go by) and files that aren't from a scope stay where they are and are listed. Finished
images don't need this: PhotonLog finds them anywhere in your processed folders.

## Stacks

PhotonLog counts a stack's real hours and nights from a list of the subs that went into it:

- **StackingWizard:** the `<stack>_receipts.txt` it writes next to the stack. Keep the stack and its receipt
  together, with the names the wizard gave them.
- **Siril:** the sequence files (`.seq`, `conversion.txt`) next to the master.
- **The Seestar's own stacks** (`Stacked_….jpg`/`.fit` in the `<target>` folder) are found without anything
  else.

Without that list PhotonLog still shows the stack, but can't tell its hours. It looks for stacks in the
Seestar's folder and in all of your processed folders, in any subfolder.

## Naming your finished images

`<ID>[_<Nickname>]_<stack>[_<variant>]_v<N>.<ext>`

| Part | What | Examples |
| --- | --- | --- |
| ID | the catalog number without spaces; the only part you must have | `M45`, `NGC7331`, `IC1805` |
| Nickname | optional, whatever you like | `Pleiades`, `PacmanNebula` |
| stack | the number of frames in the stack it came from, plus `f`; two stacks combined are joined with `+` | `304f`, `218f+304f` |
| variant | optional | `starless`, `labelled`, `zoomed` |
| v<N> | the round of processing of that stack | `v1`, `v2` |

For example `M13_HerculesCluster_406f_v2.jpg`. The stack part is what lets PhotonLog show which stack (and so
which nights) an image came from; without it, the image is matched to the newest stack before it and marked
*guess*. Words like `FINAL` or `improved` mean something only to you: the stack and the version say the same in
a way PhotonLog can read.

A copy without the stars, named `<image>_starless.jpg` next to the image, is used by some cards and videos.

## A suggested layout

Any layout works, as long as each receipt sits next to its stack. One that keeps things easy to find:

```
PROCESSED/
  M13/
    stacks/   M_13_wizardstack_406f.fits + M_13_wizardstack_406f_receipts.txt
    final/    M13_HerculesCluster_406f_v1.tiff
              M13_HerculesCluster_406f_v1.jpg
```

## Restack, or only reprocess?

- The stack is the expensive step (hours with drizzle). Keep every stack a finished image came from, with its
  receipt, and reprocess from it as often as you like: each round is a new version (`v1`, `v2`, …).
- Restack only when the data changes: a new night, other settings, another choice of nights. A new stack has a
  new frame count, and its images start again at `v1`.
- Drizzle 2× takes roughly ten times longer than a plain stack, and the file is several times bigger. Stack
  without drizzle first to check the result; drizzle the one you're going to process.

## Adding a night

- **Best:** stack all the nights' subs again in one run. One registration, one rejection, one drizzle: it comes
  out sharper than combining finished stacks.
- **Quick:** combine the finished stacks (StackingWizard and Siril both can). It's softer (one more
  resampling), there's no rejection between nights, and the result has to be cropped to the overlap. Name the
  image with both stacks, such as `218f+304f`.
- More light isn't always the better picture: compare before you replace a version.

## Stacking only some nights

To stack some of a target's nights without moving any subs, open the target in PhotonLog, tick the nights in
the **Sessions** table and press **Stacking set from the ticked nights**. That makes a folder of links to those
subs (it takes no space), to point your stacking program at. When you've moved the stack and its receipt to
your processed folder, **Remove** deletes the links; the subs stay where they were. The links only work when
the stacking folder (`stacking_dir` in `config/library.yaml`) is on the same drive as the Seestar's folder.

Useful for comparing nights (a supernova or a variable star: process each night the same way, so the
difference is real) and for leaving out a bad night. A night that looks poor is usually still worth keeping:
the stacking program already drops the bad frames.

## What can be deleted

- **Keep:** every stack a finished image came from, with its receipt, and the subs (`.fit`) in the Seestar's
  folder.
- **Can go:** stacks no image came from, your stacking program's intermediate files, and the subs' small
  `.jpg` previews if you don't look at them (PhotonLog counts each sub from its `.fit`).
