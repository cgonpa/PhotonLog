# Instagram cards (`photonlog cards`)

Instagram cards (1080 × 1440 PNG, Instagram's 3:4 portrait; 1080 × 1350 for 4:5 if picked) for Seestar S50 Pro sessions, the technical cards below,
plus [*On the sky*](#on-the-sky), a card from the Universe view. Make them from the
[Cards panel](#cards-panel) of the PhotonLog page: press **Cards** on any image, and everything the scan
knows about it is filled in.

Option 1:

1. **Object data card** — your own photo with a technical readout composed on top: object data,
   location, date and a *real* altitude curve for that night, computed with astropy for your site.
2. **"When that light left"** — how long the photons travelled, what calendar year that was, and
   two or three milestones from human history or deep time that happened around then, laid out on
   a logarithmic time axis. By default it also carries the **distance ladder**: the same log axis
   read as distance, with the object between Voyager 1, Proxima Centauri, the Galactic Center and
   Andromeda (3–4 anchors chosen to frame the object).
3. **Distance ladder** as its own card (`ladder: separate`) — the ruler plus the full table from the
   Moon to Andromeda with distance, light time and the ratio to the object.
4. **Galactic position** — a top-down polar "radar": angle = galactic longitude, radius = log
   distance from the Sun, the Galactic Center marked, a small gauge for galactic latitude, and
   readouts for l, b, distance and height above the plane. Real coordinates from astropy, no
   illustrated spiral arms.
5. **Galactic position · 3D** — the same data seen obliquely, 32° above the plane: the galactic plane
   is a tilted disc with the log-distance rings, the sky around it a wire sphere, and the object is
   lifted off the disc by its real latitude — foot point on the plane, vertical stem tagged with the
   height, arcs for l and b at the Sun, and a dotted circle on the sphere at the object's latitude.
6. **Milky Way to scale** — the whole galaxy at *linear* scale with the Galactic Center in the middle:
   a 100,000 ly disc with its thickness and bulge, rings every 10,000 ly, the Sun on its dashed orbit,
   and the object at its real Galactocentric x, y, z with the height stem. A second panel underneath
   shows the same view **lowered to the plane** (edge-on, same camera, same scale), so the object sits
   on the same vertical line as above — a dotted guide joins the two — and its height reads as a plain
   vertical offset against a kly ruler. Objects outside the galaxy (M31 …) get a direction arrow off
   the disc instead, and the lower panel becomes a **zoomed-out linear ruler** from the Milky Way to
   the object, both drawn to size (the object's size from its catalog angular size and distance);
   the header counts the gap in Milky Way diameters ("25 Milky Ways").

Visual identity: only the two colours the dual-band filter lets through — Hα red `#FF3B2F` and
OIII teal `#35E0C4` — on near-black, JetBrains Mono for data, Inter for your own text, and an
oscilloscope-style trace instead of a sky dome. A thin wavelength axis runs down the left edge
with the two lines lit at their true positions between 400 and 700 nm.

| Object data card | When that light left |
| --- | --- |
| ![object card](examples/m13_object_card.png) | ![light card](examples/m13_light_card.png) |

| Distance ladder (separate mode) | Galactic position |
| --- | --- |
| ![ladder card](examples/m13_ladder_card.png) | ![galaxy card](examples/m13_galaxy_card.png) |

| Galactic position · 3D | Milky Way to scale |
| --- | --- |
| ![galaxy 3d card](examples/m13_galaxy3d_card.png) | ![milky way card](examples/m13_milkyway_card.png) |

## How it works

| Layer | What | Why |
| --- | --- | --- |
| `photonlog/core/ephem.py` | astropy `SkyCoord` → `AltAz` for object, Sun and Moon, every 5 min from 17:00 to 09:00 local | the curve is calculated, not decorative |
| `photonlog/cards/image.py` | Pillow cover-fit to the card's shape (3:4 or 4:5) + luminance probe under the panel | picks the glass opacity/blur so text stays readable on bright frames |
| `photonlog/cards/trace.py` | NightTrack → inline SVG (grid, twilight bands, session window, marker) | pure Python, no plotting library |
| `photonlog/cards/light.py` | light-travel time, calendar year, milestone selection, log-timeline SVG | card 2 |
| `photonlog/cards/ladder.py` | reference anchors, anchor selection, log ruler SVG, ladder table | card 2 (merged) / card 3 |
| `photonlog/cards/galaxy.py` | astropy galactic l, b and Galactocentric x, y, z; polar radar SVG | card 4 · glass radar |
| `photonlog/cards/galaxy3d.py` | orthographic oblique projection of the same position: tilted disc, wire sphere, stem | card 5 · glass 3D |
| `photonlog/cards/milkyway.py` | the same camera over a to-scale disc centred on the GC; the object at linear x, y, z | card 6 · glass Milky Way |
| `photonlog/cards/words.py` | plain-language wording: display name, "A spiral galaxy", distances and sizes in words, full Moons wide, against the Milky Way, Bortle in words | glass cards |
| `photonlog/cards/glass.py` | Option 3: accent colour and glass tint from the photo, sky dome (auto-framed), altitude-through-the-night chart, the full Moons under the cover's number (`build_moons_svg`), the glass palette for the galactic drawings (`svg_design`) | glass cards |
| `data/milestones.json` | tiered milestones from 1990 back to the Big Bang | edit or extend freely |
| `data/eras.json` | eras from the smartphone age back before the Sun, for what was going on when the light left (glass session card; the shortest era holding the moment wins) | edit or extend freely |
| `photonlog/cards/templates/*.html.j2` | the two cards, HTML + CSS | real frosted glass (`backdrop-filter`), webfonts, text wrapping |
| `photonlog/cards/render.py` | Jinja2 → headless Chromium (Playwright) screenshot | pixel-exact 1080 × 1440 (or 1080 × 1350) every time |
| `data/objects.json` | local catalog (~75 Messier/NGC/IC/Sh2 targets) | no network needed; Simbad has no usable distances |
| `config/locations.yaml` | your observing sites | coordinates, elevation, Bortle |

## Setup (once)

```bash
python -m pip install -r requirements.txt
```

```bash
python -m playwright install chromium
```

```bash
python scripts/fetch_fonts.py
```

The font script downloads JetBrains Mono, Inter (including its variable font, for the light weights of
Option 3) (both OFL) into `assets/fonts/`. Without them the cards fall back to Cascadia Mono / Segoe UI.

## Render a card from the command line

```bash
python -m photonlog cards render sessions/example_m13.yaml
```

Output goes to `output/<date>_<object>.png` (and `…_light.png`). Useful flags:

- `--design classic|glass` — Option 1 (default) or Option 3
- `--card object|light|ladder|galaxy|galaxy3d|milkyway|both|all` — which card(s); default is the data card over the photo.
  With `--design glass`: `glass_cover|glass_session|glass_galaxy|glass_galaxy3d|glass_milkyway|both|all`, default `all`
- `--ladder merged|separate|off` — where the distance ladder goes (overrides the session file)
- `--lang en|es|both` — card language; `both` renders every card twice, with `_es` added to the Spanish
  filenames. Spanish translates catalog type/constellation, all labels, captions and computed sentences
  (milestones, distances, dates); it does **not** auto-translate your own `description` or `light_text` —
  add `description_es` / `light_text_es` to the session file with your own wording, used only for `es`/`both`
- `-o path.png` — choose the output file
- `--html` — also keep the rendered HTML next to the PNG (open it in a browser to tweak CSS)
- `--online` — resolve names that are not in the local catalog through Simbad (`pip install astroquery`)

```bash
python -m photonlog cards objects nebula
```

lists catalog entries matching a word.

## Plug in a new session

Copy `sessions/example_m13.yaml`, fill it in, render it:

```yaml
object: NGC 7000                 # id or alias from data/objects.json ("North America Nebula" works too)
photo: ../samples/ngc7000.jpg    # relative to the YAML file, or absolute
focus: [0.5, 0.5]                # point of the photo (x, y in 0..1) centred in the card's crop
aspect: "3:4"                    # the card's shape: 3:4 (1080 × 1440, the default) or 4:5 (1080 × 1350)
zoom: 1.0                        # 1 = photo just fills the card, 2 = twice as close
location: home                   # key from config/locations.yaml
date: 2026-08-22                 # evening date, local
session_start: "22:30"           # quoted! YAML would otherwise read 22:30 as a number
session_end: "01:15"             # times before 17:00 count as the next morning
capture_time: null               # marker on the trace; default = middle of the session
exposure: "300 × 10 s · Hα/OIII" # free text for the header line (optional)
overrides: {}                    # e.g. {distance_ly: 2200, magnitude: 4.5}
light_text: null                 # optional lead sentence for card 2; computed when empty
ladder: merged                   # distance ladder: merged into card 2, separate card, or off
description: |
  Your own words. About 120 characters fit at full size, up to ~185 at the smaller size;
  anything longer is cut with an ellipsis (you get a warning). The long story belongs in the caption.
integration_min: null           # Option 3: total integration in minutes (FITS LIVETIME / 60)
software: ""                     # Option 3: e.g. "Seestar app, Siril, GraXpert"
```

The CLI prints what it computed, e.g.

```
night    max alt 83.4° at 02:30, capture 23:25 at 57.0°, moon 4%
contrast panel luminance mean=22 p90=26 → alpha=0.65 blur=14px
```

so you can see why a panel came out darker on a bright nebula.

## Cards panel

Every image in a target window of the PhotonLog page (a processed version, an onboard stack, a crop) has a
**Cards** button, and so does the image viewer (or press `C` there). The panel shows what the scan knows,
read-only, and asks only for what it can't know:

| From the scan | Asked |
| --- | --- |
| object (a plate-solved crop that the local catalog lacks brings its own coordinates, distance and size) | the crop: drag the card preview to move the photo, scroll on it to zoom, or click the whole photo beside it |
| the night, its imaging window and the site (from the scope's GPS) | the design and the cards |
| the subs and the integration *of the stack the image was made from*, its exposures (`667 × 10/20 s` when it mixes them) and its filter | the language (English, Spanish, both) |
| the photo itself, at full resolution | your own words: Option 1's description and lead sentence, Option 3's software; a 3× copy for printing |

A stack of several nights is told by its **main night**, the one with the most subs in it: the altitude
curve and the sky dome are that night's, the subs and the integration the whole stack's, and the session
card says so ("3 nights · 11 – 14 Sep 2026" under the title, *Altitude
through the night of 11 Sep · most subs of 3 nights*). The footer of every glass card gives the range.

A crop starts from its whole frame, zoomed in so the crop is a third of the card wide.

**Shape** picks the cards' size: **3:4**, 1080 × 1440, Instagram's portrait now and the default, or **4:5**,
1080 × 1350, the shape before it (for a carousel that must match cards made before; a carousel takes the shape of
its first card). It is kept as `aspect:` in the session. The layouts were drawn on 1350 px: on the taller card
the panels that sit along the bottom (cover, frame, starless, stars, the object card's panel) move down by the
90 px, so more of the photo shows above them, the full-height panels (session, HR, galactic cards) give the
extra room to the chart, the diagram or the drawing, and *Seestar vs Hubble* to the two pictures. The crop
preview's shaded band and the Preview tab follow the shape picked.

**Preview** (the tab between *Crop* and *Rendered*) shows the ticked cards before you render them: the page
draws each one itself from the same HTML that Render screenshots, without Chromium, in about a second a card,
one after the other in carousel order. Nothing is written, not even `sessions/<image>.yaml`. *Leave out*
under a tile unticks that card. A tile stays up, dimmed, while it is drawn again after the crop or your
words change (the words once you stop typing). It shows English when English is picked and Spanish
otherwise. Two cards can't be previewed: *On the sky*, which the Universe view draws, and *Seestar vs Hubble*
until Render has looked their picture up. The page asks `/api/post/preview` (`post.preview`) for one card's
HTML at a time, with its fonts pointed at the server's `/fonts/`.

*Render* writes the PNGs into `output/cards/<image>/` (`<image>_glass_cover.png`, `…_glass_session_es.png`,
…) and shows them with download links and *Open folder*. It also saves `sessions/<image>.yaml`: the next
time you open the panel your crop and words are back, and `python -m photonlog cards render
sessions/<image>.yaml --design glass` renders the same cards from the command line. The facts are read from
the scan every time, so a rescan after a new stack updates them.

The panel is `photonlog/cards/post.py` (image → session, render) behind `/api/post` in
`photonlog/web/server.py`, and the *Cards* section of `photonlog/web/static/app.js`.

## The same set again

A better processing, or a new ★, and the old picture already has its cards and videos: the Cards panel of the
new image (and the line at the top of the target window when the ★ picture has none) offers **Same set as an older
picture**. It needs no log of its own: the old image's `output/cards/<image>/` says what was made (the file names
carry the card or the video kind, the language, the format, the 1440p size and `_draft`; a `_highres` PNG means a
3× copy was made), and `sessions/<image>.yaml` keeps its crop, words and tour. Pick which older version to copy
(the one with the newest output first), read the list of what will be made, and press *Make these N files*: the
cards render as one batch and each kind of video is queued behind whatever is rendering.

- Drafts are not redone. A card or video the new picture can't have (no distance, not plate-solved, no
  `_starless` copy, no asteroid in its subs) is skipped, and the panel says which and why.
- The crop is carried over *by the sky* when both are plate-solved: the same centre and the same field of sky on the
  new picture, even if it is another size or scale (a note says when the new picture is turned more than 2° from the
  old one, since a card's crop can't turn). A crop that was the whole photo stays the whole photo.
- The words, the shape (3:4 / 4:5), the objects ringed on *What's in this frame* (those the new picture also
  found) and the tour (stops, start, speed, fps, where a zoom ends) come along. A video kind's own file name
  doesn't say a tour's start or a zoom's direction: the saved tour does.
- The old picture's files stay; the new ones carry the new image's name. The code is `photonlog/cards/redo.py`
  behind `/api/redo`.

## Tour video

A plate-solved processed image also gets a **Video** tab in the Cards panel: a 20 to 50 s tour of the photo, or
one of the videos picked beside it. The Video button (under the target's ★ picture, or on a version) opens this tab
straight away, and the *… video* buttons in Explore open it set to that story. *Tour of the photo* holds the moves round
the photo (pull back, dive in, slow zooms, 3D fly-in and fly-out); *Or a story* the ones that tell one thing (HR
diagram, time machine, asteroid, stacking), a story the image can't have yet greyed, its tooltip saying what it needs.
Below, "under *Start*" means one of these two rows.
Every video says what it is within its first second (a Reel is judged in it): the stories have their name and a line
at the top left, and so do the tour, the 3D flights and the slow zooms, the target's name with what is coming under it
("6 galaxies hide in this photo", "Flying past 4,832 stars", "A closer look, 2.7 million light-years away"). The
words go when the camera sets off for the first stop, or just before a zoom's name comes in at its end; the first
frame is still the photo alone, so the Reel loops.
It opens on the image's own target one of two ways, picked under *Start*: *Close, pull back* starts close on
it (as close as 2× the photo's pixels, or on the middle of a target as big as the frame, like the Pleiades)
and pulls back to the whole photo; *Wide, dive in* starts on the whole photo and dives into it (M13 first,
then its galaxies), a star cluster on into its core, as deep as 2.5× the photo's pixels. A zoom straight in from the whole photo is quick at first and slower the closer it gets,
so its last stretch lingers on the stars; a zoom straight out is the same backwards, but the opening
pull-back is gentler (5 s, its speed built up slowly and eased into the whole photo) so the eye keeps its
place. Then it visits each
stop: the camera
glides there (a short hop to a neighbour, out and back in to a far one), a ring draws itself round it and a
frosted tag says what it is ("A spiral galaxy, 40 million light-years away"). It ends on the whole photo
with every ring and the *What's in this frame* title, kept above it.

- **Stops:** the objects shown in Plate solving, in a path that doesn't zigzag. Add hidden objects or stars
  with a name from the list (or click their dashed circles on the photo), take one out, move it up or down,
  hold it *Short* / *Normal* / *Long* (1.5 / 2.5 / 4 s). *Auto* zooms in on anything big enough to look
  good and only rings the rest (NGC 6207 is 128 px wide in the M13 frame: deeper would be mush); *Zoom* or
  *Ring* force one or the other. The side panel says how long the video runs.
- **Slow zoom in / Slow zoom out** (under *Start*): no tour at all. One slow zoom from the whole photo into
  the image's target (as deep as *Wide, dive in* goes), or from close on it out to the whole photo: 1 s still,
  14 s of zoom at a steady pace (the same time for every doubling, a soft cosine ramp at each end), then 4.5 s
  on the target's name, kind and distance on one frosted panel (drifting on a little closer after a zoom in).
  The zoom is centred on the target from the first frame: a straight zoom into that point, with no pan, the
  wide view being the whole photo fitted round the target (a wider blurred margin on one side, at most 1.3× the
  plain whole view). Kept on the photo's edges as the tour's views are, it used to lurch sideways halfway in.
  No stops, no rings; about 20 s. With a starless copy beside the image (`<image>_starless.jpg`, as for the
  card) its **Stars** can be kept, faded out through the middle of the zoom (the two images are crossfaded on
  the same pixels, so only the stars go) or taken out and brought back before the zoom comes to rest.
  Files: `…_ZOOM[_es]_<reel|feed>[_1440][_draft].mp4`.
- **3D fly-in** (under *Start*): the slow zoom in, in 3D, with each star at its real distance. An image with
  a `_starless` copy is offered it *instead of* the two slow zooms, and it is its first choice (a saved slow
  zoom becomes the fly-in); one without is offered the slow zooms (the command line still makes either, and
  the slow zooms' *Stars* fade, with `--stars`). The stars are
  cut out of your own photo (the photo minus its `_starless` copy, one small sprite per star) and matched to
  ESA's Gaia DR3 stars of the field, with Bailer-Jones et al.'s (2021) distances from their parallaxes
  (`photonlog/library/gaia.py`: asked once of the Gaia service at ARI Heidelberg, down to G 17, kept in
  `cache/gaia/`). The camera flies from Earth towards the target as a pinhole camera would: a star nearer than
  where it stops grows a little, speeds up and flies out of the frame, a far one barely moves, and the target
  (the starless background, your photo where no star was taken out) comes closer, 3× at least by default. The first frame
  is your photo as it is. For a nebula of our galaxy the depths are to scale (NGC 281 at 9,200 ly: the camera
  really passes the stars nearer than about 6,000 ly). A galaxy is millions of light-years beyond every star
  of ours, so its stars' distances are compressed onto a log scale in the first half of the way. Stars Gaia
  has no distance for (fainter than G 17, or not matched) stay in the background. It ends on the same name panel
  as the slow zoom, with nothing about the stars (the video shows them): when you post it, credit the
  distances in the Instagram caption (ESA/Gaia/DPAC; Bailer-Jones et al. 2021). Files:
  `…_fly[_es]_<reel|feed>…mp4`; a draft takes about a minute, plus half a minute the first time for Gaia.
  The code is `photonlog/video/fly.py`.
- **3D fly-out** (under *Start*, beside the fly-in, with a `_starless` copy too): the same flight backwards.
  It starts close on the target, the stars nearer than the camera behind it, and backs away to the photo cut
  to fill the video (no blurred margins; in a Reel a landscape photo loses its sides): those stars come in from behind the camera, large and faint, and shrink to their places, while the
  farther ones slide in from the edges as the view widens. Along the bottom, a histogram of the stars by
  distance (as in the HR video) fills as each star comes into the frame, its linear axis opening out to the
  farthest come in so far (the 99th percentile at most), with the count and "Distances: ESA/Gaia/DPAC" on its
  panel; the name panel comes in above it at the end. Only the stars that are in the frame count. Files:
  `…_FLYOUT[_es]_<reel|feed34|feed>…mp4`. With an NVIDIA card the stars are drawn on it (`photonlog/video/gpu.py`,
  CuPy): a final 1080 Reel of NGC 281 (16,757 stars) takes about 40 s instead of several minutes, the same picture;
  without one (or without CuPy) they are drawn on the CPU as before. The same goes for the fly-in.
- **HR diagram** (under *Start*): no tour. The photo's stars, from *Star distances* in Plate solving, come in
  the nearest first and fill a Hertzsprung–Russell diagram as the light-years go by: the faint dwarfs near us,
  then only brighter and brighter stars far away. Colours and distances from Gaia, asked once for the image (a
  minute the first time). Two **styles**:
  - *Over the photo* (the default, `photonlog/video/hrclean.py`): the photo fills the screen. It opens on the
    finished photo, the name comes in with "Analysing the stars in this frame" and a spinner under it, the stars
    fade out, and the empty diagram (top right) and a histogram of the stars by distance (top left, its axis
    opening out as the light-years go by) come in. The stars come back one by one, each lighting the diagram and
    the histogram as it lands. **Stars**: *Real stars* (it needs `<image>_starless.jpg`) first fades the nebula
    out, leaving the stars alone on black in the finished photo's colours (the photo minus the starless copy, so
    no `_starsonly` file is needed), then the stars; each comes back with its own light over black (the light no
    Gaia star claims at the end), and the nebula comes back under them once the colour sweep is over. *Dots* puts
    a dot in each star's colour over the photo. **3D view** (`photonlog/video/hr3d.py`) shows the same stars as
    in *Look in 3D*, a cone from the Earth out to the farthest, each landing in it as it lands on the diagram:
    *Sliding window* (the default) slides a panel in under the histogram as the stars start coming in, the cone
    turning slowly from behind the Earth round to the side while it fills (the target's own distance marked once
    the stars reach it), and slides it away before the loupe needs the place; *Instead of the histogram* puts the
    cone, seen from the side and swinging gently, where the bars were, the loupe's star ringed in it with a line
    from the Earth; *Off* is the video as before. Where the stars crowd towards the Earth their light stops at their
    mean colour, so tens of thousands of them don't burn the cone white. Then the nearest, the brightest
    to us, truly the brightest (the top of the diagram) and the farthest are ringed, the loupe under the
    histogram on each with what it is, its kind, how far and (the brightest two) how many Suns of light, and the
    Sun; the diagram grows and the kinds of star are named.
    Last, back in its corner, a band sweeps the diagram from blue to red, the stars of that colour bright on the
    photo too, the loupe on one star of each colour with its kind and temperature, while the histogram gives way to
    a bar of the stars by colour. Everything fades to the finished photo alone, the first frame, so a Reel loops
    without a cut. Only the stars inside the video's frame count: every dot is a star you can see.
  - *Card* (`photonlog/video/hr.py`): the card *What kind of stars they are* filling up, the photo small above the
    diagram, the stars coming in on both at once; then the three ringed stars, the Sun and the kinds of star.

  Files: `…_hrclean[_es]_<format>…mp4` and `…_hr[_es]_<format>…mp4`.
- **Time machine** (under *Start*, with a `_starless` copy): no tour. The stars of the photo move as Gaia measured
  them, as in Plate solving's time machine (`docs/library.md`). Made for a Reel: one trip out and one back, about
  20 s, moving by the second second. It opens on the finished photo; the target's name and the diagram of motions
  at the top right come in, and the years run forward, the sky held still, a cluster's stars flaring gold one after
  another as they set off: each star slides along its own line with a short tail (the cluster's gold; the field's
  1,500 brightest have one), the cluster's all together, leaving the nebula behind. A pause in which the tails fade
  out, so the photo alone shows the sky in so many years, while the camera closes in on the cluster where it now is
  (closer still if it has travelled near the photo's edge, so no sky past it shows). Then it rides back to today with
  it: the cluster stays put while the other stars and the nebula slide back past behind it, their tails as seen from
  the cluster. Without a cluster the way back is with the sky held still. Then it pulls out to the finished photo
  alone, so a Reel loops. The stars are cut out of the photo as for
  the 3D fly, so the first frame is the photo exactly; a star with no motion from Gaia stays where it is. A galaxy's
  core stays put (its Gaia sources are its own). *The pauses* (*Photo alone* / *Tails*) keeps the
  tails on through the pauses instead; with a globular cluster the photo alone may show a dark disc where it
  stood (the starless copy there), and the panel says so. Files: `…_time[_es]_<format>…mp4`; the code is
  `photonlog/video/timemachine.py`.
- **Asteroid** (under *Start*, once Plate solving has seen one in the image's subs): no tour. It opens on the
  finished photo; "Asteroid caught! while photographing the Pleiades" (the target, by name) comes in and the camera closes in on the patch of sky the asteroid crossed that night,
  at least 4′ wide (3.2× its way that night), with what it is, how big and how far at the top left. Then the photo
  gives way to the night's raw subs, one after another, each set on the photo's stars, so the stars stand still and the
  asteroid creeps across, ringed in gold, the time of night counting (your local time) and beside it the km it has
  gone round the Sun since the first sub ("02:49 · 138,000 km"). The subs are shown as they are, in grey: a
  sliding mean of 6 to 32 of them (as many as keep the asteroid a point), one stretch for the whole night. Then the
  photo comes back with its path drawn on it, the line fading back to let the faint streak the stack kept show, and
  under it how far it went while the subs were taken ("2 h 18 min · 193,000 km · 23.2 km/s round the Sun": the time
  from the first sub to the last, its speed round the Sun from its orbit and its distance from the Sun that night);
  then the camera pulls out to the photo alone. The subs are read from `Raw_Seestar` (a few seconds). Files:
  `…_asteroid[_es]_<format>…mp4`; the code is `photonlog/video/asteroid.py`. Credit IMCCE SkyBoT and ESA/Gaia/DPAC
  in the caption.
  - **The end** (*Solar System*, the default, or *Photo*): with *Solar System* the camera doesn't pull out after the
    path (`photonlog/video/solar.py`, a true 3-D camera). The path view becomes a card in space at the asteroid,
    square to the line of sight and as wide as the patch is there, and over it the asteroid's real way round the Sun
    in those hours (JPL's orbit) draws itself in gold to the ring: *Its real way round the Sun* beside *Its path as
    seen from the Earth*. They don't agree, because the Earth moves too (30 km/s): near opposition the Earth
    overtakes the asteroid and the line on the photo runs almost the other way (Agathe 150°, 1995 BU2 140°,
    Sanford 113°; Juvisia, far from opposition, 24°). Then the camera backs away: first the card turns once till
    the ecliptic's north is up (a Seestar photo can be any way round; M33's is 150° off), then the camera rises like a
    turntable's, the horizon level, the card going flat and
    fading, the orbit through the ring, until it looks down on it all from above; there it turns slowly 40° round the
    Sun and 28° lower and back, so each asteroid's orbit is seen tilted against the Earth's. Then the planets' orbits out to
    Jupiter, the main belt as a faint dust (the Solar System view's, about 25,000 asteroids), and every asteroid seen
    in the image's subs (each on its clearest night) with its orbit in gold. Night by night, the date counting and the
    Earth moving on between them, a gold line of sight joins each asteroid ("155 million km away · 9 light-minutes ·
    seen 22 Sep") and the Earth (drawn from the asteroid back to the Earth for the one the camera came from), then runs
    on, dashed, towards the target ("To the Triangulum Galaxy ↑, 2.7 million light-years beyond them"). The title
    says "Two asteroids caught!" when there are two. Then the camera comes back round to the card, face on, and only
    then pulls out to the whole photo, so the Reel still loops. About 15 s more with one asteroid (33 s in all; a photo stacked mirrored, as the M33,
    M13_312f, M31 v2–v4 and NGC7331_325f v1–v2 are, 3.8 s more: the camera starts behind the card, where the photo
    reads as it is, and swings half round it to the Earth's side first, and back at the end),
    2.8 s for each one after. The plane is seen from 58° above, turned so the line of sight runs up the frame; an asteroid
    stands at SkyBoT's distance along the line, and its orbit (JPL's elements, cached in `cache/orbits/`) passes
    through it. Credit NASA/JPL's Small-Body Database, IMCCE SkyBoT and JPL's approximate planetary elements
    (printed in the frame). With *Photo* it ends as before, and the file name gets `_photoend`.
- **Stacking** (under *Start*): no tour. The noise melting away as the subs add up. It opens on the finished photo;
  the name comes in, and under it how many frames went in ("803 frames, added up"; "of 10 s" when they all have the
  same exposure). The photo gives way to one raw sub, then the subs add up, doubling at an even pace, each step the
  plain mean of the subs so far. A small plot at the bottom left (lines and words over the photo, no panel) follows the faint
  light's **signal to noise** as they add up, beside the dashed √N an ideal stack follows. Both axes start at 0 and grow
  with the stack (the frames so far along, a little more than the signal to noise so far up, the y axis' marks sliding
  and fading into the next step), so the line always fills the plot and √N stays the curve that flattens out. The dot at
  the line's head says how many times one frame's it is (1× … 22×); the x axis' end says the frames and the light so
  far (*803 frames · 2 h 44 min*). The signal is the
  median of the deepest mean's pixels between 3 and 30 times its noise (nebula, arms; not stars); the noise is
  measured on the darkest 40 % of the sky. The finished photo comes back over the stack (*Stacked, then processed*),
  the plot going with the subs (the photo may have been stacked from fewer of them), and the words fade to the photo alone, so a Reel loops. The subs
  are every sub of the image's nights still in `Raw_Seestar`, read raw (one Bayer cell to a pixel, hot pixels taken
  out) and matched to Gaia's stars as for the asteroids, the field's rotation carried along the night; a sub whose
  stars don't match (cloud) is left out. One stretch for every step, the deepest one's, so the grain at the start is
  the noise there really is. Reading them takes about a minute and a half for 800 subs, the draft too. Files:
  `…_stack[_es]_<format>…mp4`; the code is `photonlog/video/stack.py`.
- **3D orbit** (under *Or a story*, with a `_starless` copy; also *3D orbit video* under the star distances in Plate
  solving): *Look in 3D* as a video, the camera turning on its own. It opens on the finished photo with the name; the
  camera first drifts sideways, hardly backing off, the photo still whole, so the near stars slide over the galaxy or
  nebula (the parallax: 2.5 s), then backs away and turns (5.5 s in all), the photo's sky fading off it (its nebula or galaxy stays, a light grid where the photo
  is), and the stars cut out of the photo (as for the fly-in) stand in front of it at their Gaia distances, a
  light-year ruler from the Earth along the bottom of the cone. With a **galaxy**, after half a turn everything goes
  to scale: the stars collapse into a dot at the Earth (*Milky Way*), the camera pulls far back and the frame's other
  galaxies with a distance slide out to theirs, the biggest six named, the ruler in millions of light-years. While it
  goes to scale (and back) the ruler's numbers travel: each mark moves as a star at its distance does, so *1,000 ly*,
  *10,000 ly* … slide into the Earth with the stars, making way as they pile up, and *100,000 ly*, *1 million ly* …
  come out of the target with the galaxies (the target's *far beyond: not to scale* fading off its words); the line
  at the top going from *To scale: our stars shrink to a dot* to *The galaxies behind it, up to 392 million
  light-years* (a word that comes onto another as the view turns fades while they overlap); it holds
  there about 6 s, slowly turning through the side view, and comes back unhurried: the camera first, then the stars
  out of the dot (about 27 s). Otherwise a whole turn round the stars (about 17 s). It ends on the photo, the
  words gone, so a Reel loops. During the turn the lens widens to the whole photo (a landscape photo in a Reel would
  be a sliver), and in a crowded field (tens of thousands of stars) the far-off ones shrink and dim so they don't pile
  into a white wedge at the Earth. Files: `…_ORBIT[_es]_<format>…mp4`; the code is `photonlog/video/orbit.py`, and a
  draft takes about 20 s.
  - **Then** (the 3D fly-in only): *3D orbit* adds it after the fly-in, in the same video: the fly-in rests on the
    target with its name (no quick zoom out), then the camera turns as it backs out through the stars, and the video
    ends on the fly-in's first frame, so it loops. Files: `…_FLYORBIT[_es]_<format>…mp4` (about 42 s for NGC 7331).
- **Speed** (the HR, time machine, asteroid, stacking and 3D videos, the orbit too): 0.5×, 0.75×, *Normal*, 1.5× or 2×. The same video
  played slower or faster: nothing is cut or added; the side panel says how long it runs.
- **Ends at** (the slow zooms and the 3D fly-in; **Starts at** for the zoom out and the fly-out): how close
  the zoom gets. A slider draws the last frame as a
  dashed box on the photo, says the detail it ends on in words ("Sharp: each pixel of the video holds 1.3 of
  your photo's", "A little soft: each pixel of your photo spread over 1.4 of the video's") and shows the middle
  of that last frame at the video's own pixels (click it for all of it), cut from the full-resolution photo by
  the server (`make.still`, kept in `cache/stills/`). Measured in the 1080 px wide video, what Instagram
  shows: from 1.5× closer than the start up to 3 video pixels per photo pixel. *Back to the default* returns
  to the zoom's own end (as deep as a dive goes; the fly-in 3× closer at least). Saved with the video.
- **Draft** renders a half-size copy in seconds, along exactly the same path; **Render video** makes the
  full one (about 30 s for 30 s of video). The footer counts the frames; *Cancel* stops it and leaves no
  half-written file.
- **The queue:** while a video renders, the same buttons read *Queue draft* and *Queue*: the next video waits and
  starts on its own when the one before ends, from any image. The Video tab lists what is waiting, each with a ×
  to take it out, and counts across all of them ("video 3 of 7", with the time left). *Cancel* stops the one
  rendering now and the next one starts.
- **In the background:** cards and videos go on rendering with the panel closed. A note in the bottom corner of
  the page shows them, folded to one line (click it for the queue and the buttons), and says when each is done.
  The cards render one batch at a time.
- **Instagram** (over the player): draws Instagram's buttons, name and caption over the video as a phone shows a
  Reel, and the safe area the text keeps to, to check nothing hides under them.
- **Watermark:** your `handle:` (`config/library.yaml`) faint at the bottom left of every video, from the first
  frame to the last, just inside the space Instagram keeps clear (`photonlog/video/watermark.py`).
- **Speed of rendering:** with an NVIDIA card ffmpeg encodes on it (NVENC: a tour about 40% faster, the same
  picture, a file about twice the size), else x264 on the CPU (`photonlog/video/encode.py`). The 3D fly-in and
  fly-out and the time machine also draw their stars on the card (CuPy, above). The stars cut out of an image for a 3D fly or the time
  machine are kept for 10 minutes, so the next video of the same image (the other language or format, the fly-in
  after the fly-out) starts in a few seconds instead of about 18.
- **Formats:** Reel 1080 × 1920 (text kept out of the top 250 and bottom 340 px, under Instagram's own
  buttons), feed 3:4 1080 × 1440 (Instagram's portrait now; *Both* makes it with the Reel) and feed 4:5
  1080 × 1350 (the older shape), or the same at *1440p* (1440 × 2560, 1440 × 1920, 1440 × 1800: the same video,
  sharper on a big screen; Instagram shows 1080); English or Spanish; **60 fps** (smoother, a slow zoom glides;
  Reels take 23 to 60 fps) or 30 fps (half the frames, twice as quick to render); H.264 (BT.709,
  `+faststart`; level 5.1 at 1440p), silent. A draft is always half of 1080, at the chosen fps.
- **Files:** `output/cards/<image>/<image>_TOUR[_es]_<reel|feed>[_<choice>…][_1440][_draft].mp4`, with
  `…_cover.png` (the last view with the title) beside a full render. A choice that isn't the default goes into
  the name, so versions made to compare sit side by side instead of replacing each other: `3Dhist` / `3Doff`
  (the HR video's 3D view), `dots` (its stars), `fade` / `fadeback` and `end0.37` (a slow zoom's stars and how
  close it ends), `rings` (the time machine's tails kept in the pauses), `0.75x` (the pace) and `30fps`. The
  defaults add nothing, so the names are as before; the video panel shows the choices on each video's button.
- **What the file really is**, in a line under the player (and under a video full screen on the phone), read from
  the MP4 with ffprobe (beside ffmpeg): `1080×1920 · 60 fps · 32.4 s · 14.1 Mbps ✓ IG · 57 MB · 0.75× · NVENC ·
  made 7 Nov 21:14`. The bitrate is the file's average; on a 1080 video (the one that goes to Instagram; a 1440 one is a copy to keep) it says *✓ IG* up to Instagram's
  25 Mbps, *⚠ over IG's 25* above.
  `video/encode.py` `probe` and `info_line`, read once per file (again only when it is made anew).
  The stops, the start, the format, the
  size, the fps and where a zoom ends are saved as `tour:` in `sessions/<image>.yaml` when a video is made, and
  come back next time.

From the command line, with the saved stops (or the default ones):

```bash
python -m photonlog video M13 M13_312f_v2.jpg --format both --lang both
```

`handle:` in `config/library.yaml` (your Instagram name, with or without the `@`) is printed on the right of the
end title's header. `--draft` for the quick copy, `--fps 30` or `60`, `--opening dive` or `pullback` and
`--res 1440` or `1080` instead of the saved ones. It needs ffmpeg (on the PATH, or `ffmpeg:` in
`config/library.yaml`). `--opening zoomin` or `zoomout` makes the slow zoom instead, `--stars keep|fade|back`
its stars; `--opening fly` the 3D fly-in. The code is `photonlog/video/`: `tour.py` (the camera: van Wijk & Nuij's smooth
zoom-and-pan between views, the timeline, the slow zoom's and its stars' fade), `frames.py` (the photo through the camera from a pyramid of
resolutions, so a close view comes from the full-resolution pixels; the rings), `overlay.py` (the tags and
title, drawn once by Chromium in the glass cards' style and frosted frame by frame), `encode.py` (ffmpeg),
`make.py` (the library side) and `job.py` (the page's render in the background).

## On the sky

A card from the Universe view: standing on Earth, inside the sky, looking at the target among the
constellations and the Milky Way band, with your photo on its ring and no other target in sight. The header
says where it is ("In the sky, it sits in *Hercules*", "Seen from Earth · 22,200 light-years away"), in
English or Spanish. It is offered in both designs. The page server renders it (the Universe page in its
export layout at the card's size, 1080 × 1440 or 1080 × 1350, `universe.html?export=1&only=<target>`). From the command line, which serves the
page for a moment on a free port and leaves the session YAML alone:

```bash
python -m photonlog cards sky M13 M13_406f_v1.jpg --lang both
```

`--highres` adds the 3× copy. It writes `output/cards/<image>/<image>_universe_sky[_es].png`.

## Adjusting things

- **Crop**: `zoom` magnifies the photo (1 = it just fills the card) and `focus` is the point
  that ends up centred, so together they pan and zoom the card's window (3:4 or 4:5). The Cards panel shows
  a live preview of the crop with the panel bands shaded. For the M31 sample `focus: [0.5, 1.0]`
  keeps the bottom of the frame so M110 sits just above the panel.
- **Design tokens**: colours, fonts and the wavelength axis live in `photonlog/cards/config.py` (`DESIGN`).
  Layout is in `photonlog/cards/templates/object_card.html.j2`.
- **Trace geometry**: `photonlog/cards/trace.py` (`TraceGeometry`, altitude range −20…90°).
- **New objects**: add a row to `data/objects.json` (J2000 degrees, distance in light-years,
  size in arcmin as `"major×minor"`). Aliases are matched ignoring case, spaces and punctuation.
- **New sites**: add a key under `sites:` in `config/locations.yaml`.

## Card 2 — how the milestones are chosen

Light-travel time is the distance in light-years. The year is `session year − distance`
(shown exactly below 10,000 years, rounded to three significant figures above). From
`data/milestones.json` the card takes the closest younger event, the closest older event and one
"context" step at least 3× further away, so the reader gets a bracket around the moment plus a
sense of scale. The axis is logarithmic and covers only the range those events need (at least
1.5 decades); decade lines, 2× and 5× ticks are labelled. Anything older than 4.54 billion years
gets an "older than the Earth" line. Add your own milestones to the JSON (`year` for datable
events, negative for BCE; `years_ago` for deep time) — the selector picks them up automatically.

## Distance ladder and galactic position

- **Anchors** live in `photonlog/cards/ladder.py`: Moon, Sun, Voyager 1 (hard-coded ≈ 172 AU for
  2026-09 — it gains ~3.6 AU a year, update `VOYAGER1_AU`/`VOYAGER1_ASOF` occasionally), Proxima
  Centauri, the Galactic Center (26,500 ly ≈ 8.12 kpc) and Andromeda. The ruler shows the two
  nearest anchors below the object and the nearest above (shifted when the object sits at an end);
  the Andromeda anchor is dropped when the object *is* M31. The standalone card's table lists them all.
- **Galactic position**: `SkyCoord(ra, dec, distance).galactic` gives l and b; the Galactocentric
  frame gives x, y, z for the distance from the Galactic Center and the height above the plane
  (only reported for objects inside ~50,000 ly). The plot looks down from the north galactic pole:
  l = 0° (Galactic Center) is up, l increases counter-clockwise, radius is log distance from the Sun
  (10 ly at the centre, outer ring at 100,000 ly or one decade beyond the object). Decade rings are
  solid, 5× rings dotted, the Galactic Center distance ring dashed.
- **Galactic position · 3D**: same l, b and log radius, but projected orthographically from a camera on
  the l = 180° side, 32° above the plane (`SphereGeometry.tilt_deg`; 90° would give the radar back).
  Direction is true — l is swept along the disc from the Galactic Center, b lifted out of it — and the
  length of the ray is log distance, so the stem height is *not* to scale; the tag on it carries the
  real height (astropy's Galactocentric z, which includes the Sun's own ~68 ly above the mid-plane).
- **Milky Way to scale**: same camera, but centred on the Galactic Center at linear scale
  (`MapGeometry`, 440 px = 50,000 ly, 38° tilt). The disc is a slab ±1,000 ly thick with a 5,000 ly
  bulge — the sizes in `photonlog/cards/milkyway.py` are round textbook numbers, no spiral arms. Objects
  farther than 1.25 disc radii from the GC, or more than 40,000 ly above or below the plane, are off
  the map: the card draws the Sun→object direction as an arrow and states the distance as a multiple
  of the disc's 100,000 ly diameter. The camera is turned 25° off the Sun–GC line
  (`MapGeometry.azimuth_deg`) so that the edge-on panel does not put the Sun in front of the GC.
- **Lower panel**: the edge-on view keeps the map's scale and alignment; for tall stems the baseline
  slides down (or up) inside the panel (M3 at +33 kly), and only if even that is not enough does the
  strip shrink — then the guide line is dropped and the kicker says "reduced to fit". Ruler ticks are
  always true. The zoomed-out ruler picks a 1/2/5 tick step, draws the Milky Way as a lens when it is
  at least a few pixels wide and as a dot otherwise (M51 at 27 Mly: 270 Milky Ways).
- **Graceful degradation**: both need a distance. An object without one (a Simbad lookup, or a
  catalog row with `distance_ly: null`) skips the ladder and the galaxy card with a note instead of
  guessing; the photo card still renders.

## Reading the trace

- teal line — object altitude; dimmed below the dashed horizon
- red band — your session window; red dot — marker time (capture) with time · altitude
- grey shading — sky brightness: day, civil, nautical and astronomical twilight (from the Sun's altitude)
- dotted grey — Moon altitude when it is up; illumination is shown in the header (`MOON 4%`)
- `MAX` — culmination altitude and local time

## Roadmap

- Sky comparison card: Bortle and real visibility across your three sites.
- Alternative compositions (HUD annotations, side spine) as selectable templates — the renderer is
  template-agnostic.
