# Creates PhotonLog.lnk next to run_photonlog.bat: a shortcut Windows lets you pin to the taskbar / Start.
# (A bare .bat can't be pinned, so the shortcut runs it through cmd.exe.) Re-run it if the folder is moved.
$root = Split-Path -Parent $PSScriptRoot
$bat  = Join-Path $root "run_photonlog.bat"
$icon = Join-Path $root "assets\photonlog.ico"

$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut((Join-Path $root "PhotonLog.lnk"))
$lnk.TargetPath       = Join-Path $env:SystemRoot "System32\cmd.exe"
$lnk.Arguments        = "/c `"$bat`""
$lnk.WorkingDirectory = $root
$lnk.IconLocation     = "$icon,0"
$lnk.Description      = "PhotonLog - Seestar imaging database"
$lnk.Save()
Write-Host "Created" (Join-Path $root "PhotonLog.lnk")
