# PhotonLog on macOS and Linux

PhotonLog was made on Windows, and everything in the README holds on a Mac or a Linux computer too. Only
installing and starting it differ: `run_photonlog.sh` does there what `run_photonlog.bat` does on Windows.

## What you need

| | macOS (Homebrew) | Debian / Ubuntu |
|---|---|---|
| Python 3.13 or newer | `brew install python@3.13` | `sudo apt install python3.13 python3.13-venv` (Ubuntu 24.04: from the deadsnakes PPA, or `uv python install 3.13`) |
| Tk, for *Browse…* in Settings | `brew install python-tk@3.13` | `sudo apt install python3-tk` (or `python3.13-tk`) |
| ffmpeg, for the videos | `brew install ffmpeg` | `sudo apt install ffmpeg` |
| Siril, for plate solving | the macOS build from [siril.org](https://siril.org/) in `/Applications` | `sudo apt install siril`, or the AppImage from siril.org |

Python 3.13 or 3.14 is the safe choice: a newer Python can be out before the libraries PhotonLog uses have
caught up. `run_photonlog.sh` looks for `python3.13` first, then `python3.14`, then `python3`.

Without Tk, everything works except the folder picker: type the folder's path into Settings instead.

## Install and start

```bash
cd PhotonLog
./run_photonlog.sh
```

The first run installs everything into `.venv` (about 1 GB, 5 to 10 minutes, once), then scans your folders
and opens <http://127.0.0.1:8765/>. If the install stops, run it again and it carries on. The terminal window
is PhotonLog's server: closing it, or Ctrl+C, stops the page. Anything after the script's name goes to
`python -m photonlog`, for example `./run_photonlog.sh serve --no-scan`.

On Linux, Chromium (which draws the cards) needs some system libraries. If the cards don't render, install
them once:

```bash
sudo .venv/bin/python -m playwright install-deps chromium
```

### Something to click

```bash
scripts/make_app.sh
```

- **macOS:** makes `PhotonLog.app` in the PhotonLog folder. Drag it to the Dock or to `/Applications`. It
  opens Terminal with the server log, as the `.bat`'s window does on Windows.
- **Linux:** adds PhotonLog to the applications menu (`~/.local/share/applications/photonlog.desktop`).

Run it again if you move the PhotonLog folder.

## What's different

- **Deleting** a video (or a card from the phone viewer) moves it to the Trash, where it can be restored, as
  the Recycle Bin does on Windows.
- **Open folder** opens the Finder on a Mac, the desktop's file manager on Linux.
- **Siril's settings** (which star catalogue it uses) are read from
  `~/Library/Application Support/org.siril.Siril/siril` on a Mac and `~/.config/siril` on Linux. If yours
  are elsewhere (the Flatpak keeps them in `~/.var/app/org.siril.Siril/config/siril`), set
  `siril_settings` in `config/library.yaml`. If PhotonLog can't find `siril-cli`, set `siril_cli` to it, for
  example `/Applications/Siril.app/Contents/MacOS/siril-cli`.
- **Stacking sets** are hard links, so `stacking_dir` must be on the same disk as `raw_dir`, as on Windows.
  Disks formatted exFAT or FAT (many external drives) and most network shares can't hold hard links at all: keep
  stacking sets on an APFS or ext4 disk, or set `stacking_links` to `symlink` or `copy`
  ([docs/library.md](library.md#drives-and-network-shares)).
- **Folder and file names** are case-sensitive on Linux (and on case-sensitive Mac volumes): `M 31_sub` and
  `m 31_sub` are two folders there.
