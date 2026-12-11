# PhotonLog on the phone

The library to look at on the phone (Android, or any phone browser), opened straight from this PC: the targets, each
one's processed images in order (newest first), the facts, the cards, the videos and the stats. Nothing is made on
the phone: the scan, plate solving, Gaia and the renders all stay on the PC, and the phone shows what they made.
It needs PhotonLog running on the PC; there is no offline copy.

## Share on my network

Press **Phone** at the top of the PhotonLog page, then **Share on my network**: it shows this PC's address on each
network (e.g. `http://192.168.178.69:8770/`, *Ethernet*) and a QR code for it. Scan it with the phone's camera, or
type the address in Chrome, then ⋮ → *Add to home screen* for a shortcut.

What the phone gets, per target: its processed images (and the crops shown in the library, under *Cut from this
frame*), else its photos (the Moon), else its newest onboard stack, so no target is empty; each one's thumbnail and
large copy (the page's own, up to 2,400 px, shown full screen), a 1,600 px copy for the target's page (made once
into `cache/phone/`, about half the bytes), the cards rendered for it (not the 3× copies) and its finished videos
(no drafts; the 1080 one when a 1440 one is there too).

- **Always what the PC has now**: built on the fly from the library (rebuilt at most every 20 s), with the cards,
  the videos (they can be skipped through) and the Solar System view. The page says *live from the PC*. Look-only,
  but for *Make on the PC* (cards or a video rendered here), *Delete* on a card or video, and *Keep turn* on a
  processed picture.
  *Make on the PC → Video* has the PC's tours and stories (HR diagram, time machine, asteroid, stacking, 3D orbit;
  the 3D ones need `<image>_starless.jpg`), and after the 3D fly-in a *Then* choice: end on the name or go on into
  the 3D orbit. *Asteroid* is greyed out, with why, until Explore → Asteroids on the PC finds one in the subs.
- **Light on mobile data**: the phone keeps each picture 5 minutes; after that it only asks whether it changed, and
  an unchanged one costs a few hundred bytes instead of the picture again. Browsing a few targets is about
  5–15 MB; a video about 70 MB, and only when played.
- **On until you stop it**: once on it starts with PhotonLog every time (`phone_share: true` in
  `config/library.yaml`), so it is there when you are away. **Stop sharing** turns it off.
- **From outside the house**: through a VPN into the home network. The FRITZ!Box has WireGuard built in (*Internet →
  Permit Access → VPN (WireGuard)*): with the WireGuard app on the phone switched on, the same address works from
  anywhere. Tailscale works too, if it's installed: the popover then also lists the PC's Tailscale address.
- **Android's Nearby devices permission**: newer Android keeps a browser away from everything on the home network
  until it has it. Without it the phone says *This site can't be reached* and nothing even reaches the PC (nor
  the FRITZ!Box at `192.168.178.1`). Brave asks for it; Chrome may not: Settings → Apps → Chrome → Permissions →
  *Nearby devices* → Allow. Check this first when the phone can't open the address.
- **Windows' firewall**: the first time, Windows asks whether Python may be reached on the network: allow it. It
  keeps phones out of a network it calls *Public* (the popover says so next to the address): make the home network
  *Private* (Settings → Network & internet → Ethernet or Wi-Fi → *Private network*).
- **Its own port** (8770; `share_port` in `config/library.yaml` to change it) and its own small server: it answers
  only for the viewer's files, the library's pictures, cards and videos; the PhotonLog page and its buttons stay on
  this PC alone.

The code is `photonlog/web/share.py`, serving what `photonlog/web/phone.py` (`collect`) gathers.

## On the phone

- **Targets**, newest activity first, with a search (name, id, kind, constellation).
- **A target**: one picture large, the ★ one picked in the page (else the newest), with its date, integration, subs
  and nights; under it the other versions as a row of small pictures to swipe, a tap showing that one large. Its
  cards and videos follow in rows of their own: each video a still with a short name (*Tour*, *3D fly-in*, *HR
  diagram*…), playing full screen with *English · Español* under it when both were made. The cards show in one
  language too, with the same *English · Español* switch on their row (a card made in only one language shows
  anyway); the last one chosen is kept on the phone, else the phone's own language, else English. The facts
  (kind, constellation, distance, size, magnitude, the fun fact) fold under *Facts*.
  The stills are one frame of each video, made once with ffmpeg into `cache/phone/`.
- **Solar System** (above the search, once an asteroid has an orbit; only in the copy on the phone, since live from
  the PC it is the Universe's fourth tab and the list shows Universe alone): the same view as on the PC, your asteroids on
  their orbits among the planets and the main belt, the nights and the lines of sight, and each one's
  *Asteroid* video in its panel (the same file as the picture's video tile), and the Sun, the Moon and the planets
  you shot. Dragging turns it with the finger, as a globe.
- **Universe** (above the search, live from the PC only): the PC's own Universe view, served by
  the share as it is: sky, globe and true-distance views and the Solar System as its fourth tab, the replay, the
  layers, the altitude of a target over your site, a tap on a target for its panel and pictures, *Open in library*
  to its page here. Look-only: no
  wishlist, distances, online lookup or export (the page is marked `look-only` and `universe.js` leaves them out),
  and the search finds only your targets and the catalog.
- **Next to other telescopes** (under the videos): the same field from a sky survey (DSS2 or Pan-STARRS), the
  Legacy Surveys, Hubble or Webb, beside your photo, star for star, each with its credit under it and in the
  viewer; or their close-up of the target beside the same piece of your photo. Crops have them too (Stephan's
  Quintet from NGC 7331's frame), each version its own, as its box differs. **Slider** (beside the heading, or
  under a picture in the viewer) puts your photo and one other in the same place, the other uncovered right of a
  divider the finger drags; with three pictures, the buttons under it choose which one goes against yours. Pinch
  or double tap zooms both together, one finger moves round once zoomed (drag the divider's handle then);
  *Side by side* goes back to swiping through them. What the PC page hasn't fetched yet is
  fetched for the phone in the background while the share is on (at most every 15 minutes; the phone's next load
  shows them). A source CDS can't reach is skipped for the rest of that run and tried again next time.
  The code is `fill_survey` in `photonlog/web/phone.py`, using `photonlog/library/survey.py`'s own fetches and cache.
- **Stats** (above the search): the PC's Stats tab in one column, all years and filters: the summary first, then hours
  by night (by month once there are four months), top targets, object types, the records (farthest, nearest,
  smallest, faintest), the distance ladder, the farthest ten, locations, optics, filters and sub exposures. There
  is no hover on a phone: a tap on a column or a bar shows what the PC's tooltip says, under its chart; a target's
  bar or record opens its page. The numbers come with the library (`stats` in `data.js`, `_stats` in `phone.py`).
- **Explore** (*Explore · what's in it*, under a solved picture: plate solving): the photo on top, pinch or double tap
  to zoom, and a tab for each layer the PC has worked out, its list under it (the handle above the tabs makes the
  list taller). A tap on the photo or a row says what is there and glides to it.
  - *In the frame*: the rings and names of the objects solving found, gold the target, red the ones with a card
    of their own, dashed the ones only in the Universe view (the ignored ones left out), and the stars with a name.
  - *Distances*: Gaia's stars as dots in their own colour (or by distance), the brighter the bigger, the nearest
    and the farthest named; the histogram, the HR diagram and the list. **Look in 3D** (where the PC has made the
    scene: press *Look in 3D* there once) opens the PC page's own 3D view, full screen: one finger turns it, two
    come closer, with its switches (nebula or galaxy, the light-year ruler, galaxies to scale); the phone's Back
    or × returns to the plate solving. The 6,000 brightest go on the phone (all
    the numbers are of every star); a cluster's members always.
  - *Asteroids*: the way each body went while the subs were taken, and a link to its orbit in the Solar System.
  - *Time machine*: the stars moving over the starless copy (the photo dimmed without one), ▶ and the years'
    slider, *Sky fixed* or travelling with the cluster, trails, and the diagram of motions.
  Only what is already done on the PC goes in: an image whose distances or asteroids weren't asked for there shows
  the tabs it has. The star-colour buttons (one colour's stars alone) stay on the PC. Written by
  `photonlog/web/phone_solve.py` into `cache/phone/solve/`, again only when the solve, the distances, the
  asteroids or `config/crops.yaml` changed.
- **The viewer**: tap a picture or a card for the whole screen; double tap for 3×, swipe or tap the sides for the
  next. Nothing can be changed there but for Delete and Keep turn (below). On a processed version (live only),
  *Turn ↻* under the caption turns the picture a quarter turn clockwise; *Keep turn* then saves the turn on the PC, as
  the PC viewer's Keep turn does (the file, its starless and stars-only copies and its plate solve; see
  [library.md](library.md)), and the page loads again with it turned. A video full screen has its facts under its name, as
  the PC's player shows them: size, fps, length, bitrate (on a 1080 video, ✓ IG up to Instagram's 25 Mbps), MB, speed, encoder and
  when it was made.
- **Delete** (a card or video full screen, under its caption): asks first, then moves it to the PC's Recycle Bin,
  where it can be restored. A card goes in every language it was made in (and its 3× copy); a video in each of its
  languages and sizes, with its `_cover.png` (drafts and versions with other choices stay). It refuses while the
  file is open on the PC, e.g. playing in the PhotonLog page: close it there and try again.

The code is `photonlog/web/phone.py` (what the phone gets), `photonlog/web/share.py` (serving it) and
`photonlog/web/phone/` (the viewer); the Solar System view is taken from
`photonlog/web/static/solar.*`, with its data from `photonlog/library/orbits.py`.
