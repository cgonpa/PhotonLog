#!/usr/bin/env bash
# PhotonLog on macOS and Linux: what run_photonlog.bat does on Windows.
#
#   ./run_photonlog.sh                     the first run installs, then every run scans and opens the page
#   ./run_photonlog.sh --no-launch         install (or check the install) and stop: for a server, before its
#                                          systemd unit starts PhotonLog
#   ./run_photonlog.sh serve --no-browser  anything else is passed on to python -m photonlog
#
# On a Mac, scripts/make_app.sh makes a PhotonLog.app to double-click instead (see docs/platforms.md).

# Always run from this script's own folder, wherever it was started from.
cd "$(dirname "$0")" || exit 1

VENV_PY=".venv/bin/python"

launch=1
if [ "${1:-}" = "--no-launch" ]; then
  launch=0
  shift
fi

# The first Python 3.13 or newer on the PATH. 3.13 and 3.14 first: the libraries' wheels come a while after a
# new Python does.
find_python() {
  for c in python3.13 python3.14 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sys; sys.exit(sys.version_info < (3, 13))" 2>/dev/null; then
      echo "$c"
      return 0
    fi
  done
  return 1
}

no_python() {
  echo "PhotonLog needs Python 3.13 or newer, and this computer doesn't have it."
  if [ "$(uname)" = "Darwin" ]; then
    echo "Get it with Homebrew:  brew install python@3.13 python-tk@3.13"
    echo "or from https://www.python.org/downloads/"
  else
    echo "Get it from your distribution (Debian/Ubuntu: python3.13 python3.13-venv python3-tk),"
    echo "or with uv:  uv python install 3.13"
  fi
  echo "More in docs/platforms.md."
}

install() {
  echo "First start: installing what PhotonLog needs. This takes 5 to 10 minutes, only once."
  echo
  PY="$(find_python)" || { no_python; return 1; }
  echo "[1/4] Making PhotonLog's own Python folder (.venv) with $("$PY" --version)..."
  if ! "$PY" -m venv .venv; then
    echo "Python couldn't make the folder. On Debian/Ubuntu, install python3.13-venv (or your version's) first."
    return 1
  fi
  echo "[2/4] Installing the libraries (astropy, numpy, OpenCV, Playwright and the rest)..."
  "$VENV_PY" -m pip install --disable-pip-version-check -r requirements.txt || return 1
  echo "[3/4] Installing the browser that draws the cards and videos..."
  "$VENV_PY" -m playwright install chromium || return 1
  echo "[4/4] Downloading the fonts..."
  "$VENV_PY" scripts/fetch_fonts.py || return 1
  cp requirements.txt .venv/requirements.txt
  echo "Installed." > .venv/installed.txt
  echo
  # Not needed to run, so only said: the folder picker of the setup screen, and Chromium's system libraries
  if ! "$VENV_PY" -c "import tkinter" 2>/dev/null; then
    echo "Note: this Python has no Tk, so Browse... in Settings can't open a folder picker (type the path instead)."
    echo "      Homebrew: brew install python-tk@3.13   Debian/Ubuntu: sudo apt install python3-tk"
  fi
  if [ "$(uname)" = "Linux" ]; then
    echo "Note: if the cards don't render, Chromium is missing system libraries. Install them once with:"
    echo "      sudo $VENV_PY -m playwright install-deps chromium"
  fi
  echo "Installed."
  echo
}

echo "Starting PhotonLog, the imaging database..."
echo "(this window shows the server log - closing it or Ctrl+C stops the page)"
echo

# The first start installs what PhotonLog needs into .venv (once; the marker says it finished).
if [ ! -f .venv/installed.txt ]; then
  if ! install; then
    echo
    echo "The installation did not finish. Fix what it says above, then run ./run_photonlog.sh again:"
    echo "it carries on from where it stopped."
    exit 1
  fi
fi

# After an update adds a library to requirements.txt, install what's new. A normal start skips this: the copy
# kept in .venv from the last install still matches.
if ! cmp -s requirements.txt .venv/requirements.txt; then
  echo "PhotonLog's libraries have changed since the last start: installing what's new..."
  if "$VENV_PY" -m pip install --disable-pip-version-check -q -r requirements.txt; then
    cp requirements.txt .venv/requirements.txt
  else
    echo "Couldn't install them now, maybe this computer is offline. PhotonLog starts anyway and tries again next time."
  fi
  echo
fi

# The cards are rendered by Playwright's own Chromium build; this is a no-op once it is present,
# but re-downloads it after a Playwright upgrade bumps the browser revision.
"$VENV_PY" -m playwright install chromium

if [ "$launch" = 0 ]; then
  echo "Installed in $(pwd)/.venv. Start it with: $(pwd)/$VENV_PY -m photonlog"
  exit 0
fi
exec "$VENV_PY" -m photonlog "$@"
