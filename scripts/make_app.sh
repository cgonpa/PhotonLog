#!/usr/bin/env bash
# What make_shortcut.ps1 does on Windows, for macOS and Linux: something to click that starts PhotonLog in a
# terminal window (its server log; closing the window stops the page). Run it once run_photonlog.sh has
# installed PhotonLog, and again if the folder is moved.
#
#   macOS: PhotonLog.app next to run_photonlog.sh; drag it to the Dock or /Applications.
#   Linux: a PhotonLog entry in the applications menu (~/.local/share/applications/photonlog.desktop).

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "Run ./run_photonlog.sh once first: this needs the Python it installs (.venv)."
  exit 1
fi

# The icon, from the Windows one: icon(ICO, OUT) writes its largest size as OUT (.icns or .png)
icon() {
  "$PY" - "$1" "$2" <<'EOF'
import sys
from PIL import Image
im = Image.open(sys.argv[1])
im.size = max(im.info["sizes"])
im.load()
im.save(sys.argv[2])
EOF
}

if [ "$(uname)" = "Darwin" ]; then
  APP="$ROOT/PhotonLog.app"
  rm -rf "$APP"
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  icon "$ROOT/assets/photonlog.ico" "$APP/Contents/Resources/photonlog.icns"
  cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>PhotonLog</string>
  <key>CFBundleDisplayName</key><string>PhotonLog</string>
  <key>CFBundleIdentifier</key><string>org.photonlog.launcher</string>
  <key>CFBundleExecutable</key><string>PhotonLog</string>
  <key>CFBundleIconFile</key><string>photonlog</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
</dict>
</plist>
EOF
  # Terminal runs the script, so the server log shows as in the .bat's window
  cat > "$APP/Contents/MacOS/PhotonLog" <<EOF
#!/bin/sh
exec open -a Terminal "$ROOT/run_photonlog.sh"
EOF
  chmod +x "$APP/Contents/MacOS/PhotonLog"
  echo "Created $APP"
else
  DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
  mkdir -p "$DIR/applications" "$DIR/icons"
  icon "$ROOT/assets/photonlog.ico" "$DIR/icons/photonlog.png"
  cat > "$DIR/applications/photonlog.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=PhotonLog
Comment=Seestar imaging database
Exec="$ROOT/run_photonlog.sh"
Path=$ROOT
Icon=$DIR/icons/photonlog.png
Terminal=true
Categories=Science;Astronomy;
EOF
  echo "Created $DIR/applications/photonlog.desktop"
fi
