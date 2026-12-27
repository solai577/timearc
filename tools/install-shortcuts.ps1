# Recreate the TimeArc desktop and Start Menu shortcuts.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "TimeArc.exe"
$icon = Join-Path $root "TimeArc.ico"

if (-not (Test-Path $exe)) {
  Write-Host "TimeArc.exe was not found next to this script." -ForegroundColor Red
  exit 1
}

$shell = New-Object -ComObject WScript.Shell
$places = @(
  [Environment]::GetFolderPath("Desktop"),
  (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
)

foreach ($place in $places) {
  if (-not (Test-Path $place)) { continue }
  $lnk = Join-Path $place "TimeArc.lnk"
  $shortcut = $shell.CreateShortcut($lnk)
  $shortcut.TargetPath = $exe
  $shortcut.WorkingDirectory = $root
  $shortcut.IconLocation = $icon
  $shortcut.Description = "TimeArc - local screen time tracker"
  $shortcut.WindowStyle = 1
  $shortcut.Save()
  $legacy = Join-Path $place "StayFree.lnk"
  if (Test-Path $legacy) { Remove-Item $legacy -Force }
  Write-Host "Created $lnk"
}
