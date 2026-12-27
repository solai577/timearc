# Rebuild the two small .NET Framework helpers with the in-box compiler.
# Run stop.bat first; Windows locks a running tray/launcher exe.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "csc.exe was not found. Install the .NET Framework 4.x developer tools."
}
if (Get-Process TimeArc, TimeArcTray -ErrorAction SilentlyContinue) {
    throw "Close TimeArc first: run stop.bat, then rebuild."
}

Push-Location $root
try {
    & $csc /nologo /target:winexe /out:TimeArc.exe /win32icon:TimeArc.ico `
        /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
        desktop\TimeArcLauncher.cs desktop\AssemblyInfo.cs
    if ($LASTEXITCODE -ne 0) { throw "TimeArc.exe build failed." }

    & $csc /nologo /target:winexe /out:TimeArcTray.exe /win32icon:TimeArc.ico `
        /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
        /reference:System.Web.Extensions.dll `
        desktop\TimeArcTray.cs desktop\TrayAssemblyInfo.cs
    if ($LASTEXITCODE -ne 0) { throw "TimeArcTray.exe build failed." }

    Write-Host "Built TimeArc.exe and TimeArcTray.exe"
} finally {
    Pop-Location
}
