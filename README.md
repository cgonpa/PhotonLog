# PhotonLog

**Explore everything your telescope saw.** Log your nights, discover what's hiding in your photos, and fly
through the Universe to where your targets really are.

PhotonLog works with the Seestar and DWARFLAB Dwarf smart telescopes today. Point it at the folder you copy off
your telescope and the folder of your processed pictures. It builds
one local page with every night, target, stack and finished image. From there you can plate-solve a photo to
see what else is in the frame, how far its stars are (from Gaia), which asteroids your subs caught and which
stars changed brightness; visit your targets in a 3-D Universe; and make Instagram-ready cards and videos.

It reads the files the scope and your processing tools write, so there's nothing to type in: what an image
is, which stack it came from and which picture stands for a target all come from file names.

| Universe: Local Group | Universe: Milky Way | Globe |
| --- | --- | --- |
| ![universe local group](docs/examples/universe_localgroup.png) | ![universe milky way](docs/examples/universe_milkyway.png) | ![universe globe](docs/examples/universe_globe.png) |

> **A hobby project, shared as is.** I built PhotonLog for my own Seestar S50 Pro and use it every clear
> night. It's free to use and change (GPL v3 licence). Bug reports are welcome, but there's no promise of
> support or new features.

## What you need

- **Windows** (10 or 11). On **macOS or Linux**, see [docs/platforms.md](docs/platforms.md).
- **A Seestar or a Dwarf** (made and tested with the Seestar S50 Pro; the S50 and S30 write the same kind of files.
  Dwarf support is tested with a Dwarf mini; the Dwarf 3 and Dwarf II are built in from their specifications).
- **Python 3.13 or newer** (developed on 3.14), from [python.org](https://www.python.org/downloads/).
  In its installer, tick **Add python.exe to PATH**.
- Optional, for some features:
  - [ffmpeg](https://ffmpeg.org/) for the videos (`winget install ffmpeg`)
  - [Siril](https://siril.org/) for plate solving (and everything that builds on it: star distances,
    the time machine, asteroids)
  - An NVIDIA graphics card makes the 3-D star flights in the videos faster (optional CuPy line in
    `requirements.txt`)

None of these are bundled. You install them yourself, and PhotonLog finds them.

## Install and start

1. Download PhotonLog (the green **Code** button → **Download ZIP**) and unzip it wherever you like.
2. Double-click **`run_photonlog.bat`**. (On macOS or Linux, run `./run_photonlog.sh`: [docs/platforms.md](docs/platforms.md).)

**The first double-click installs everything** PhotonLog needs into its own folder (`.venv`): the libraries,
the browser that draws the cards, and the fonts. That takes about 1 GB of disk space and 5 to 10 minutes, only
once. Then it opens <http://127.0.0.1:8765/> in your browser. If the install stops (no internet, say),
double-click again and it carries on. The black window is PhotonLog's server: closing it stops the page.

The first start also downloads the star and sky data for the Universe view.

**The first time**, a setup screen opens by itself:

1. **Your telescope's folder:** the folder you copy off the scope (a Seestar's has `M 31`, `M 31_sub`, … inside;
   a Dwarf's is its `Astronomy` folder).
   *Browse…* opens Windows' folder picker.
2. **Your processed images:** the folders with your finished pictures.
3. **Save and scan.** PhotonLog reads your files and finds the places a Seestar has been from the GPS
   position it saves in every file (a Dwarf saves none: add your sites with *+ Add a site*). Give each place a
   name and its Bortle number, remove the example site
   (Greenwich), and save once more.

You can change all this later with **Settings** in the top bar. The settings live in `config/library.yaml`
and `config/locations.yaml`, if you prefer a text editor. The first start makes them from the
`*.example.yaml` files beside them, and they stay yours: git ignores them, so updating PhotonLog never
overwrites them.

How to name your processed files so PhotonLog recognises them: [docs/workflow.md](docs/workflow.md).

Press **Rescan** after a new night, a new stack or a new processed image. Everything stays on your computer.
The only network access is looking things up in public catalogues (Gaia, SIMBAD, JPL, sky surveys), plus
the phone viewer if you turn it on.

## The page

**Top bar**

| Button | Does |
| --- | --- |
| **Universe** | your targets in 3-D, from the sky over your site to their true distances; when each is up, night by night and through the year |
| **Solar System** | the asteroids your subs caught, on their real orbits, and the line of sight to your target on that night |
| **Guide** | the workflow and stacking guide: from your telescope to a finished image |
| **Phone** | a copy of the library for your phone, offline, or shared live on your home network with a QR code |
| **Settings** | your folders, your observing sites (found from a Seestar's GPS, or added by hand), your telescopes and your Instagram name |
| **Solve all** | plate-solves every image that isn't solved yet, in the background |
| **Rescan** | read the folders again |

**Tabs**

| Tab | What |
| --- | --- |
| **Targets** | a card per target, filtered by year, type, site and filter |
| **Timeline** | the nights, one after another |
| **Stats** | hours by month and by night, and the rest of the numbers |
| **Explore** | plate-solve a processed image, then: what else is in the frame, the stars' distances, the HR diagram, the time machine, asteroids, and the stars your subs saw change brightness |

**A target's window** (click its card): its picture (★ picks which one stands for it), the processed
versions with the stack each came from, the subs night by night, and the photo *next to other telescopes*
(a sky survey, Hubble or Webb, star for star, always with its credit).

**Cards and videos**: cards for Instagram (3:4 or 4:5) filled in from the scan, and videos of a
plate-solved image: a tour of the photo, a 3-D flight through its stars, the HR diagram filling up,
an asteroid crossing your subs. English or Spanish.

## Documentation

| Document | About |
| --- | --- |
| [docs/workflow.md](docs/workflow.md) | folders and file names, stacking and reprocessing, adding a night |
| [docs/library.md](docs/library.md) | where the numbers come from; stacks; moving a library to another computer; plate solving, star distances, the time machine, asteroids; the Universe and Solar System views |
| [docs/cards.md](docs/cards.md) | the cards, the Cards panel, and every video |
| [docs/phone.md](docs/phone.md) | the copy for the phone |
| [docs/platforms.md](docs/platforms.md) | installing and running on macOS and Linux |

## Credits

Star positions, distances and motions: ESA/Gaia/DPAC. Object lookups: SIMBAD (CDS, Strasbourg).
Asteroids: IMCCE SkyBoT and the NASA/JPL Small-Body Database. Sky-survey, Hubble and Webb images are
shown with their own credits. PhotonLog isn't affiliated with ZWO (the makers of the Seestar), DWARFLAB (the Dwarf), Siril,
RC-Astro or AstroWizard.

## Licence

Copyright © 2026 astrocarlosg.

PhotonLog is free software: you can use it, change it and share it under the terms of the
[GNU General Public License, version 3](LICENSE) or (at your option) any later version. If you share a
changed version, it has to stay under the GPL too, with its source code. PhotonLog comes with no warranty.
