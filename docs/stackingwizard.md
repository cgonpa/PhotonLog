# StackingWizard

A free stacker for smart-telescope nights by Luke Newbould ("Lukomatico"), the sibling of AstroWizard.
It is a public beta with no manual; this page is written from its screens, its Workbench help texts,
our receipts and its changelog. Build used here: **2026-10-07** (Beta 4.7.1 "Moonrise"). Beta 4.8
"Polyglot" (2026-10-17) is out; see *What changed in Beta 4.8* below. The screenshots and our receipts are
still from 4.7.1.

- Page and downloads: <https://astrowizard.lukomatico.com/stackingwizard.html>
- Changelog (detailed, the closest thing to a manual): <https://astrowizard.lukomatico.com/changelog.html>
- Bugs and thoughts: wizard@lukomatico.com (every mail is read, none is answered). Press
  **copy the receipts** on *The Stack* and paste them into the mail with a screenshot.

Screenshots are in `docs/img/stackingwizard/`.

## Our conventions

- Point the wizard at a **stacking set** (`python -m photonlog stackset TARGET`, see `library.md`), not at
  `Raw_Seestar`: the stack, its receipt, the sketch and the frame cache (up to ~50 GB while it runs) then
  land in `STACKING/` instead of the raw folder.
- When a stack is kept, move it **with its receipt** to `PROCESSED/<ID>/stacks/`. PhotonLog reads the
  receipt to know which subs and nights are in the stack; a stack without its receipt loses that.
- The `*_sketch_1toN.png` it writes is a quarter-size preview of the canvas made before the vote. Nothing
  uses it; it can go.

## The four pages

The tabs at the top are the steps; **the Workbench** (gear, top left) holds the settings; *Support this
project* and *The Wizard's Fellowship* are the donation pages.

### 1 · The Pile

![The Pile](img/stackingwizard/1-pile.webp)

- **Choose the night's folder**: the folder itself (its files look greyed out in the picker). Headers are
  read and the frames sorted into Lights, Darks, Flats and Bias / dark flats; clicking a tile points that
  pile at its own folder (subfolders included).
- *Already got finished stacks? Pick them to combine…* jumps to the combine section of *The Handoff*;
  *…or pick loose files for a pile* takes single files.
- **Mosaic**: Auto, One canvas, Panels, Off. Auto decides from the pointings: a single-pointing night is
  stacked **plain** ("Auto would stack this night plain"), a walk or mosaic on a **canvas** (see *Two ways
  to stack* below). Panels takes named panels, pointings, or one folder per panel.
- *Colours wrong, or should this be colour? Pick the pattern* sets the Bayer pattern by hand.
- **Looks right – grade the night →** continues; *start fresh* clears the pile.

Without calibration frames it says so ("the wizard stacks without them tonight"); the Seestar never
writes darks or flats, so ours always run that way.

### 2 · The Looking Glass

![The Looking Glass](img/stackingwizard/2-looking-glass.webp)

Every sub is graded on background, star sharpness, star count and trailing, against the best frames of
its own night.

- **Grade the pile – start here** runs the grading; the line beside it counts good and suspect frames.
- **How picky?** is the *mood*: **lenient** keeps more, **standard**, **ruthless** "culls the way a careful
  eye would". It moves the line between good and suspect; it is written in the receipt (`mood: lenient ·
  487 of 614 frames kept`).
- The note under it says why frames were set aside, e.g. for M45: 127 of 614 as cloud or haze (noisier and
  patchier sky 118, fewer stars 29, trailed stars 11; a frame can have several reasons).
- The table: keep, frame, grade, sky glow, noise, stars, star size, trailing, verdict. Tick or untick by
  hand (arrows walk the list, space keeps or drops, shift-click ticks a run, a column heading sorts);
  *tick all*, *untick all*, *grades → CSV*, *move the unticked aside*.
- **The Magnifier**: the night as a chart (sky glow, star size, stars from first frame to last), the whole
  frame (*bird's eye*) and a 1×–4× *pixel peeper*; *Blink vs ref*, *set as reference*.
- **Begin stacking with N frames →**; *working files: choose a drive…* moves the frame cache (Beta 4.8:
  the drive you choose is respected, and the receipt names it when space falls short).
- Beta 4.8 adds a **fourth mood, manual (Configure)**: you set your own limit for each column of the
  table; a blank limit does not judge, and the verdict names the line that failed. Not tried here yet.

This mood filter removes **whole frames**. It is not the Workbench's cloud verdict, which removes
**patches inside frames that were kept** (see *Dark squares* below).

### 3 · The Stack

![The Stack, running](img/stackingwizard/3-stack-running.webp)

Live progress (frames aboard, minutes of photons, how much cleaner than one frame, frames left), the
Workbench choices that differ from the defaults, two previews and the receipt as it is written. *stop*
ends the run without saving; **copy the receipts** copies the log for a bug report.

![The Stack, done](img/stackingwizard/3-stack-done.webp)

When it is done the line reads e.g. `stacked · 472/487 frames · 2.6 hours of photons · 2.5% of pixel
votes clipped · ~21.7× SNR · stacked in 19m 41s`. The stack is **autosaved** next to the frames
(`autosaved: …\M_45_wizardstack_472f.fits`) with its `_receipts.txt`. Frames it cannot align are
`[skip]` ("only 4 stars agree – no confident match") and are not in the count.

### 4 · The Handoff

![The Handoff](img/stackingwizard/4-handoff.webp)

- **Save the stack** (somewhere else), **Send to AstroWizard** (the AstroWizard it found is shown; *use a
  different one…*), **copy the receipts**.
- **Already got stacked files or masters and want to combine them?** Add other nights' stacks (same
  telescope and camera only); the wizard aligns them by their stars, weighs each by its own noise and
  combines them into one deeper stack. This is option A of *Adding a night* in `workflow.md` ("stack the stacks") built in,
  e.g. for NGC 7331 `218f` + `304f`.

## The Workbench

![The Workbench, top](img/stackingwizard/workbench-1.png)
![The Workbench, bottom](img/stackingwizard/workbench-2.png)

*These choices last*: **This session only** (back to the defaults when the wizard next opens) or
**Forever**. The help texts can be hidden with the switch at the top. Saved in
`%APPDATA%\StackingWizard\settings.json` under `workbench`; every choice that is not the default is named in
the receipt (`[workbench] cloud and haze verdict: Off`). *Reset all to the wizard's defaults* at the
bottom.

| Lever (`settings.json` key) | Choices, **default** first | When to change it (the wizard's own advice, shortened) |
| --- | --- | --- |
| Cloud and haze verdict (`cloud`) | **Sky only, at cloud scale**, Every cell (the earlier way), Off | Every cell if a thin cloud was plainly on the sky and the stack still shows it. **Off if a bright nebula or a galaxy's core comes out patchy, or with dark squares beside it.** |
| Outlier rejection in the final vote (`reject`) | **Normal**, Gentle, Strict | Strict when trails, plane lights or hot pixels survive. Gentle when a faint object looks noisier or eaten away, or with only a handful of frames. |
| Plane and satellite trails (`trails`) | **Left out of the stack**, Left to the vote | Leave it on; only that trail's pixels leave that one frame. Left to the vote to compare with and without. |
| Each frame's own sky shape (`flatten`) | **The wizard's (walks yes, panels no)**, On, Off | Off with proper flats on a night that is neither a walk nor a mosaic. On if a single-pointing smart-telescope night shows a bright corner or a tilted sky. |
| The canvas's large gradient (`trend`) | **Left in**, Taken off | Left in when the stack goes on to AstroWizard (its Background step sees the nebula). Taken off for a walk or mosaic with a plain light-pollution slope that is not going to AstroWizard. |
| Vignetting measured from the walk (`vignetting`) | **Off**, On | On for a Seestar or Dwarf walk without flats when the stack has dark corners or a bright middle. |
| Twin sample on panels (`twin`) | **On**, Off | Softens a faint pattern of squares on mosaics built from finished panels (stars ~4 % wider). No difference to a walk of raw frames. |
| Drizzle (`drizzle`) | **Off**, 2x | 2x when stars are small (2–3 px across) and the frames drifted, 20 frames or more. Off for mosaics of finished panels, few frames, or a grainy stack. Four times the size, much slower (NGC 281: 20 min plain, ~3 h drizzled). |
| A box on the sketch before the vote | **No: vote on the whole canvas**, Yes: wait for my box | Yes when a big walk covers far more sky than the picture you want: the vote then only works on your box. For the next stack only, never remembered. Since Beta 4.8 a boxed stack matches the same area of the full stack (the warp grid now starts at the canvas corner, so older stacks may differ by an invisible amount). |
| Hot pixels on a night without darks (`hotpix`) | **Repaired**, Left as they are | Left as they are if a bright star comes out with a dented or flattened heart. Darks take over when supplied. |
| Memory in the final vote (`memory`) | **Normal**, Careful | Careful on a laptop with 8 GB or less, when a stack crawled at the end or Windows warned about memory. Slower, but it finishes. |

## What changed in Beta 4.8 "Polyglot" (2026-10-17)

From the changelog; we have not rerun our stacks with it yet.

- **Languages**: English plus German, French, Italian, Spanish, Japanese, Chinese (simplified and
  traditional), Korean, Hindi, Arabic, Norwegian, Swedish and Danish. A fresh install follows the system
  language; a change applies at the next start. The translations are not checked by native speakers.
- **Stack consistency**: mono and planar frames read in bands during the vote could shift by a pixel, so
  the same night could stack differently on different days. Fixed. **Bayer nights, which is every Seestar
  night, were never affected**, so our existing stacks stand.
- **LIVETIME** now sums only the frames actually laid. PhotonLog still ignores it and sums the exposure of
  each sub in the receipt (see `library.md`), which is right for every build.
- **Target names** like `M51`, `m51` and `M 51` are one target.
- Frames whose sky tilts more than 1 % get a receipt note naming the lever (probably *Each frame's own
  sky shape*). Very large bias piles are brewed in bands instead of failing on memory.
- Smaller: the Looking Glass table draws correctly at 125 % and 150 % Windows scaling; the Pile's notes
  fit the page; the progress clock counts depth rather than tiles; the app no longer crashes at start on a
  font warning.
- The contact address is a **read-only mailbox**: it says so now, as we already wrote above.

**Not mentioned in the changelog**: the dark-squares issue below. Assume it is still there until a stack
from 4.8 shows otherwise.

**The manual mood in the receipt** (first seen on M33 `599f`, build 2026-10-19): the mood line names the
lines set, `mood: Manually Configure (stars >= 200, trailing <= 0.25) · 601 of 1108 frames kept`.
PhotonLog's parser (`photonlog/library/stacks.py`) takes any mood text before ` · N of M frames kept` and
shows a manual stack as `manual lines: …`. Still to check: that the words stay English with a non-English
interface; if they do not, the parser finds no stack in that receipt at all (every line before a mood line
is skipped).

The manual lines judge every sub against the same limit, unlike the three moods, which grade each sub
against the best frames of **its own night**. A night that is bad from end to end therefore passes a mood
almost whole: M33 `871f` (standard) kept 359 subs of Sep 11 with a median trailing of 0.70, and its stars
came out doubled; `trailing <= 0.25` and `stars >= 200` kept 59 of them and the stars came out round.

## AstroWizard "The Wizard's Words" (2026-10-17)

AstroWizard has no page of its own here; it is the step after the stack. Release notes that touch our
workflow:

- **Crops keep the plate solution**, so sky-based features still work on a cropped image. Relevant to the
  plate-solve crops: check that a crop saved by 4.8-era AstroWizard solves the same as the full frame.
- **Combined pictures record their total hours in the header.**
- Fixes to NoiseX / BlurX display (a black screen or stars only), undo and redo of the Scrying Orb (they
  keep star layers), Combine Mono Channels messages, GraXpert's `model.zip` (unpacked by the wizard), and
  a note for wide fields instead of a misleading pointing message.
- Same languages as StackingWizard; its console stays in English on purpose, for bug reports. The signature
  logo has a "Solid logo" option; Cmd+Q on a Mac cleans up working files like the close button.

### A starless copy afterwards, from the TIFF (2026-10-30)

No need to process again to get a starless copy you forgot to save: AstroWizard **opens the finished TIFF**
(`PROCESSED/<ID>/final/…_v1.tiff`; the console: "TIFF loaded and converted to 32-bit FITS working file").
Then **Step 8: Final Polish → 0. Star Management → Remove Stars (SXT)** runs StarXTerminator on it ("Stars
Removed & Saved!"); StarNet2 is the free path, and *Replace Stars* puts them back. The TIFF has the same frame as
the JPG, so the copy lines up pixel for pixel with it; save it as `<image>_starless.jpg` beside the JPG
(`PROCESSED/AstroWizard/JPGs/`) and PhotonLog offers the *Without the stars* card and the videos that use it.

The catch, seen on M45 `487f`: StarXTerminator leaves **the brightest stars in** as soft white blobs with their
halos (Alcyone, Atlas, Electra, Maia, Merope …), and only the faint ones go. It may still do for the 3-D fly-in's
parallax: its star sprites are the photo minus the starless copy, so the faint stars slide as they should,
while a bright one mostly stays in the background and only the part SXT took off it moves (a faint double
while it slides: look at a draft first). Less good for the *Without the stars* card, where the blobs show. Starting from the stack instead (a starless copy before the
stretch) may take the bright ones out better: untested.

## Two ways to stack

The receipts show two different pipelines, and which one runs changes what can go wrong:

| | Plain | Canvas |
| --- | --- | --- |
| When | single-pointing night, drizzle off (Mosaic: Auto) | drizzle 2x, or a walk / mosaic |
| Receipt lines | `frame cache: 48.5 GB in …`, `sigma-clipping the final stack (median-anchored, N frames)` | `[canvas] the walk anchors on …`, `[levels] … N cells of the canvas`, `[cloud] …`, `[vote] tiles of 256 px` |
| Output size (S50 Pro) | the reference frame, 2160 × 3840 | the union of all frames (field rotation makes it larger), at the drizzle scale |
| Sky levels | per frame | solved per frame **on a grid of cells** (64 px at 2x) against its neighbours |
| Cloud verdict | none | per cell, set by the `cloud` lever |

## Known issue: dark squares (cloud verdict)

![M13 406f bottom](img/stackingwizard/issue-m13-406f-patches.webp)
![M45 487f centre](img/stackingwizard/issue-m45-487f-patches.webp)

Canvas stacks can show darker, hard-edged squares or staircases: M13 `406f` along the bottom edge, M45
`487f` beside the bright stars. Not the drizzle itself, which works per pixel.

What we measured:

- **M13 406f** (drizzle 2x, cloud default): the steps fall on multiples of 64 px in the output (bottom edge
  at y 7808 = 122 × 64), the cells of the `[levels]`/`[cloud]` grid, not the 256 px vote tiles; about 0.6 %
  of the sky. The receipt: `192 patches in 98 frames`. The patches sit where coverage is thin, and the
  night of Sep 11 was hazy (median green gain 1.36, up to 1.85, against 1.05 on Sep 14).
  ![M13 grid](img/stackingwizard/issue-m13-406f-grid.png)
- **M45 487f vs 472f**: the same 487 frames stacked plain with cloud off (`472f`, 15 frames could not be
  aligned) has none of the squares. Star-aligned, 487f − 472f leaves 4 dark patches (−0.3 to −0.6 % of
  the sky, 40–176 px across), all **4.0–4.7 cells from a bright star**. The receipt gives bright stars a
  zone where the cloud verdict is silent ("the brightest reaches 5 cells"); the squares sit at its edge.
  ![M45 487f vs 472f](img/stackingwizard/issue-m45-487f-vs-472f.png)
  ![487f minus 472f](img/stackingwizard/issue-m45-487f-minus-472f.png)
- **M45 again with drizzle 2x and cloud Off** (same 487 frames, same mood, same canvas): against the plain
  `472f` it leaves **no** dark or bright patch above the noise (0.1 % of the sky). Against the first 487f,
  which differs only in the cloud lever, the difference is a staircase of cells around the bright stars and
  along the canvas edges: the cloud verdict alone made the squares. The canvas's own cell levels did not
  (`[levels]` still ran, cells agreeing to 5.9 % of the sky). Cloud off cost nothing visible: 487 of 487
  frames, 6.7 % of pixel votes clipped, 2 h 33 min.
  ![cloud sky minus cloud off](img/stackingwizard/issue-m45-cloud-sky-minus-cloud-off.png)
  ![cloud off minus plain](img/stackingwizard/issue-m45-cloud-off-minus-plain.png)

Cause: just outside a bright star's zone, the halo and the nebula differ from frame to frame (haze widens
halos, two nights differ), so frames there disagree with their neighbours by more than the 2 % line and
are masked as cloud, cell by cell. The frames left in those cells have smaller halos, so the cells come out
darker. The same happens where a walk's edge is covered by few frames. The changelog fixed the same family
of bug twice ("a dark box on a bright star", Beta 4.1; "an arc of dark cells near a bright star", Beta 4.3),
and Beta 4.4 says patches now "fade with a soft edge", which these do not.

Which stacks can have it: those whose receipt reports cloud patches. M45 487f (1193 patches in 443
frames), M33 871f (163), M13 406f (192), NGC 457 827f (50), M45 203f (49), IC 1805 419f (1). Those with
`no patch found` cannot: NGC 2419 484f, NGC 281 667f, NGC 7331 218f and 304f.

What to do:

1. **Cloud and haze verdict: Off** for bright nebulae, galaxy cores and nights without real cloud (the
   lever's own advice). Measured on M45: the squares go, nothing else changes.
2. Or stack plain (drizzle off), which has no cells at all.
3. Or leave the hazy night out with a stacking set of the clear nights.
4. Cropping helps only at the edges; the core named in the header (`WZCORE*`) can still contain squares.
5. Background extraction does not remove a hard-edged step.

A rerun with other levers keeps the stack's name (`M_45_drizzle2x_wizardstack_487f` both times), and
PhotonLog knows a wizard stack by that name: keep one of the two, not both, or the second receipt is read
as a copy of the first.
