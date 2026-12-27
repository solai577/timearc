# Build the TimeArc desktop release.
#
# Run from anywhere:
#   powershell -ExecutionPolicy Bypass -File .\build.ps1
#
# The build is intentionally boring: pinned packages in .build\venv, the same
# tests used during development, a frozen onedir app, then Inno Setup.  The
# resulting installer is written to release\TimeArcSetup-<version>.exe and a
# SHA-256 checksum is written beside it.
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

function Get-BuildPython {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        $exe = (& py -3.13 -c "import sys; print(sys.executable)" 2>$null)
        if ($LASTEXITCODE -eq 0 -and $exe) {
            return $exe.Trim()
        }
    }
    throw "Python 3.13 x64 was not found. Install it from python.org (or the Microsoft Store), then run this script again."
}

function Get-InnoCompiler {
    $candidates = @(
        $env:ISCC,
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
    ) | Where-Object { $_ -and (Test-Path $_) }

    if (-not $candidates) {
        throw "Inno Setup 6 was not found. Install it from https://jrsoftware.org/isdl.php or set ISCC to the full path of ISCC.exe."
    }
    return [string](@($candidates)[0])
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$Label
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE."
    }
}

function Resolve-SignTool {
    $override = $env:TIMearc_SIGNTOOL
    if (-not [string]::IsNullOrWhiteSpace($override)) {
        $candidate = $override.Trim().Trim('"')
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            throw "SIGNING FAILED: signtool.exe not found at TIMearc_SIGNTOOL=$candidate"
        }
        return (Resolve-Path -LiteralPath $candidate).Path
    }
    $command = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }
    $programFilesX86 = [Environment]::GetFolderPath("ProgramFilesX86")
    if ([string]::IsNullOrWhiteSpace($programFilesX86)) {
        $programFilesX86 = ${env:ProgramFiles(x86)}
    }
    $kitsBin = if ($programFilesX86) { Join-Path $programFilesX86 "Windows Kits\10\bin" } else { $null }
    if ($kitsBin -and (Test-Path -LiteralPath $kitsBin -PathType Container)) {
        $latest = Get-ChildItem -LiteralPath $kitsBin -Directory -ErrorAction SilentlyContinue |
            Sort-Object -Property @{ Expression = { try { [version]$_.Name } catch { [version]"0.0.0.0" } } } -Descending |
            ForEach-Object { Join-Path $_.FullName "x64\signtool.exe" } |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
            Select-Object -First 1
        if ($latest) {
            return $latest
        }
    }
    throw "SIGNING FAILED: signtool.exe not found. Install the Windows SDK Signing Tools (Windows Kits 10) or set TIMearc_SIGNTOOL to the full path of signtool.exe."
}

function Get-SigningConfig {
    $thumb = $env:TIMearc_SIGN_THUMBPRINT
    if ($thumb) {
        $thumb = ($thumb -replace '\s', '').ToUpperInvariant()
    }
    $pfx = $env:TIMearc_SIGN_PFX
    if ($pfx) {
        $pfx = $pfx.Trim().Trim('"')
    }

    if ([string]::IsNullOrWhiteSpace($thumb) -and [string]::IsNullOrWhiteSpace($pfx)) {
        Write-Host "SIGNING: skipped (no certificate configured)"
        return $null
    }
    if (-not [string]::IsNullOrWhiteSpace($thumb) -and -not [string]::IsNullOrWhiteSpace($pfx)) {
        throw "SIGNING FAILED: set only one of TIMearc_SIGN_THUMBPRINT or TIMearc_SIGN_PFX."
    }

    $timestampUrl = $env:TIMearc_TIMESTAMP_URL
    if ([string]::IsNullOrWhiteSpace($timestampUrl)) {
        $timestampUrl = "http://timestamp.digicert.com"
    } else {
        $timestampUrl = $timestampUrl.Trim()
    }

    if (-not [string]::IsNullOrWhiteSpace($thumb)) {
        $cert = $null
        foreach ($store in @("Cert:\CurrentUser\My", "Cert:\LocalMachine\My")) {
            $match = Get-ChildItem -Path $store -ErrorAction SilentlyContinue | Where-Object {
                $_.Thumbprint -and ($_.Thumbprint -ieq $thumb) -and $_.HasPrivateKey
            } | Select-Object -First 1
            if ($match) {
                $cert = $match
                break
            }
        }
        if (-not $cert) {
            throw "SIGNING FAILED: certificate not found with a private key for thumbprint $thumb (checked Cert:\CurrentUser\My and Cert:\LocalMachine\My)."
        }
        $signTool = Resolve-SignTool
        Write-Host "SIGNING: enabled (certificate $($cert.Thumbprint), signer $($cert.Subject))"
        return [pscustomobject]@{
            Mode         = "thumbprint"
            Thumbprint   = $cert.Thumbprint
            Pfx          = $null
            PfxPassword  = $null
            TimestampUrl = $timestampUrl
            SignTool     = $signTool
        }
    }

    if (-not (Test-Path -LiteralPath $pfx -PathType Leaf)) {
        throw "SIGNING FAILED: certificate not found: $pfx"
    }
    $signTool = Resolve-SignTool
    $password = $env:TIMearc_SIGN_PFX_PASSWORD
    if ($null -eq $password) {
        $password = ""
    }
    Write-Host "SIGNING: enabled (PFX $((Resolve-Path -LiteralPath $pfx).Path))"
    return [pscustomobject]@{
        Mode         = "pfx"
        Thumbprint   = $null
        Pfx          = (Resolve-Path -LiteralPath $pfx).Path
        PfxPassword  = [string]$password
        TimestampUrl = $timestampUrl
        SignTool     = $signTool
    }
}

function Invoke-SignAndVerify {
    param(
        [Parameter(Mandatory = $true)][string]$Path
    )
    if (-not $signing) {
        return
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "SIGNING FAILED: file not found: $Path"
    }
    $signArgs = @("sign", "/fd", "SHA256", "/tr", $signing.TimestampUrl, "/td", "SHA256")
    if ($signing.Mode -eq "thumbprint") {
        $signArgs += @("/sha1", $signing.Thumbprint)
    } else {
        $signArgs += @("/f", $signing.Pfx)
        if ($signing.PfxPassword) {
            $signArgs += @("/p", $signing.PfxPassword)
        }
    }
    $signArgs += $Path

    & $signing.SignTool @signArgs
    if ($LASTEXITCODE -ne 0) {
        throw "SIGNING FAILED: signtool exit $LASTEXITCODE"
    }
    $signature = Get-AuthenticodeSignature -FilePath $Path
    if (-not $signature -or $signature.Status -ne "Valid") {
        $status = if ($signature) { [string]$signature.Status } else { "Unknown" }
        throw "SIGNING FAILED: $status"
    }
    if (-not $signature.TimeStamperCertificate) {
        throw "SIGNING FAILED: no timestamp"
    }
    $subject = if ($signature.SignerCertificate) { $signature.SignerCertificate.Subject } else { "" }
    Write-Host "SIGNED: $Path signer=$subject"
}

$python = Get-BuildPython
$venv = Join-Path $root ".build\venv"
$venvPython = Join-Path $venv "Scripts\python.exe"

Write-Host "== TimeArc release build =="
Write-Host "Python: $python"
Write-Host "Root:   $root"

if (-not (Test-Path $venvPython)) {
    Write-Host "`n[1/6] Creating build environment"
    Invoke-Checked -FilePath $python -ArgumentList @("-m", "venv", $venv) -Label "venv creation"
} else {
    Write-Host "`n[1/6] Reusing build environment"
}

Write-Host "`n[2/6] Installing pinned build dependencies"
Invoke-Checked -FilePath $venvPython -ArgumentList @(
    "-m", "pip", "install", "--disable-pip-version-check", "--upgrade", "pip"
) -Label "pip upgrade"
Invoke-Checked -FilePath $venvPython -ArgumentList @(
    "-m", "pip", "install", "--disable-pip-version-check",
    "-r", (Join-Path $root "requirements-desktop.txt")
) -Label "dependency install"

$signing = Get-SigningConfig
$signed = [bool]$signing
$signedLabel = if ($signed) { "yes" } else { "no" }

if (-not $SkipTests) {
    Write-Host "`n[3/6] Running unit tests"
    Invoke-Checked -FilePath $venvPython -ArgumentList @(
        "-m", "unittest", "discover", "-s", "tests", "-v"
    ) -Label "unit tests"
} else {
    Write-Host "`n[3/6] Skipping unit tests (-SkipTests)"
}

Write-Host "`n[4/6] Freezing the app"
$locked = Get-Process TimeArc -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -and $_.Path.StartsWith((Join-Path $root "dist"), [StringComparison]::OrdinalIgnoreCase)
}
if ($locked) {
    throw "Close the packaged TimeArc running from dist before building: $($locked.Id -join ', ')"
}
Invoke-Checked -FilePath $venvPython -ArgumentList @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "TimeArc.spec"
) -Label "PyInstaller"

$frozenExe = Join-Path $root "dist\TimeArc\TimeArc.exe"
$frozenWeb = Join-Path $root "dist\TimeArc\_internal\web\index.html"
$frozenIcon = Join-Path $root "dist\TimeArc\_internal\TimeArc.ico"
foreach ($required in @($frozenExe, $frozenWeb, $frozenIcon)) {
    if (-not (Test-Path $required)) {
        throw "The frozen build is missing $required."
    }
}

if ($signing) {
    Invoke-SignAndVerify -Path $frozenExe
}

Write-Host "`n[5/6] Self-checking the frozen app"
$version = Start-Process -FilePath $frozenExe -ArgumentList "--version" -PassThru -Wait
if ($version.ExitCode -ne 0) {
    throw "The frozen app failed its --version check (exit $($version.ExitCode))."
}
$smoke = Join-Path $root ".build\release-smoke"
if (Test-Path $smoke) { Remove-Item $smoke -Recurse -Force }
$savedEnv = @{}
foreach ($name in @("TIMearc_DATA_DIR", "TIMearc_MUTEX", "TIMearc_TRACKER_MUTEX", "TIMearc_DISABLE_AUTOSTART", "TIMearc_DISABLE_UPDATE_CHECK")) {
    $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
$env:TIMearc_DATA_DIR = $smoke
$env:TIMearc_MUTEX = "TimeArcBuildSmoke"
$env:TIMearc_TRACKER_MUTEX = "TimeArcTrackerBuildSmoke"
$env:TIMearc_DISABLE_AUTOSTART = "1"
$env:TIMearc_DISABLE_UPDATE_CHECK = "1"
$smokeApp = $null
try {
    $tracker = Start-Process -FilePath $frozenExe -ArgumentList @("--tracker", "--once") -PassThru -Wait
    if ($tracker.ExitCode -ne 0) {
        throw "The frozen tracker failed its one-shot check (exit $($tracker.ExitCode))."
    }
    if (-not (Test-Path (Join-Path $smoke "usage.db"))) {
        throw "The frozen tracker did not create usage.db in its data directory."
    }

    # Start the real windowed executable (console=False -> sys.stderr is None)
    # and fetch the dashboard over HTTP.  This catches bugs that only appear
    # in the frozen build, such as static files failing when stderr is absent.
    $smokeApp = Start-Process -FilePath $frozenExe -ArgumentList @(
        "--background", "--no-tray", "--no-window", "--no-tracker",
        "--data-dir", $smoke, "--port", "18987"
    ) -PassThru
    $runtimePath = Join-Path $smoke "runtime.json"
    $smokePort = 0
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $runtimePath) {
            try {
                $runtime = Get-Content $runtimePath -Raw | ConvertFrom-Json
                $smokePort = [int]$runtime.port
                $health = Invoke-RestMethod -Uri "http://127.0.0.1:$smokePort/api/health" -TimeoutSec 2
                if ($health.ok) { break }
            } catch { }
        }
        if ($smokeApp.HasExited) { break }
        Start-Sleep -Milliseconds 250
    }
    if ($smokePort -le 0) {
        throw "The frozen app did not start its local HTTP service."
    }
    $indexResponse = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$smokePort/" -TimeoutSec 5
    if ($indexResponse.StatusCode -ne 200 -or $indexResponse.Content -notmatch "TimeArc") {
        throw "The frozen app returned an invalid dashboard page (status $($indexResponse.StatusCode))."
    }
    $scriptResponse = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$smokePort/app.js" -TimeoutSec 5
    if ($scriptResponse.StatusCode -ne 200 -or $scriptResponse.RawContentLength -lt 1000) {
        throw "The frozen app could not serve app.js."
    }
    $quit = Start-Process -FilePath $frozenExe -ArgumentList @("--quit", "--data-dir", $smoke) -PassThru -Wait
    if ($quit.ExitCode -ne 0) {
        throw "The frozen app failed its --quit check (exit $($quit.ExitCode))."
    }
    if (-not $smokeApp.WaitForExit(10000)) {
        throw "The frozen app did not exit after --quit."
    }
} finally {
    if ($smokeApp -and -not $smokeApp.HasExited) {
        Stop-Process -Id $smokeApp.Id -Force -ErrorAction SilentlyContinue
    }
    foreach ($name in $savedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($name, $savedEnv[$name], "Process")
    }
    Remove-Item $smoke -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host "Frozen app, tracker, and dashboard HTTP checks passed."

if ($SkipInstaller) {
    Write-Host "`n[6/6] Skipping installer (-SkipInstaller)"
    Write-Host "Done: $frozenExe"
    Write-Host "SIGNED=$signedLabel"
    exit 0
}

Write-Host "`n[6/6] Building the installer"
$iscc = Get-InnoCompiler
$versionMatch = Select-String -Path (Join-Path $root "desktop\paths.py") -Pattern '^VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
if (-not $versionMatch) { throw "Could not read VERSION from desktop\paths.py." }
$version = $versionMatch.Matches[0].Groups[1].Value
$installer = Join-Path $root "release\TimeArcSetup-$version.exe"
if (Test-Path $installer) { Remove-Item $installer -Force }
Invoke-Checked -FilePath $iscc -ArgumentList @((Join-Path $root "installer\TimeArc.iss")) -Label "Inno Setup"
if (-not (Test-Path $installer)) {
    throw "Inno Setup reported success but $installer is missing."
}

if ($signing) {
    Invoke-SignAndVerify -Path $installer
}

$hash = (Get-FileHash -Algorithm SHA256 -Path $installer).Hash.ToLowerInvariant()
$exeHash = (Get-FileHash -Algorithm SHA256 -Path $frozenExe).Hash.ToLowerInvariant()
$size = [int64](Get-Item -LiteralPath $installer).Length
$sums = Join-Path $root "release\SHA256SUMS.txt"
Set-Content -Path $sums -Value "$hash  TimeArcSetup-$version.exe" -Encoding ascii
$buildInfoPath = Join-Path $root "release\build-info.json"
$buildInfo = [ordered]@{
    version    = $version
    signed     = $signed
    installer  = "TimeArcSetup-$version.exe"
    size       = $size
    sha256     = $hash
    exe_sha256 = $exeHash
    built_at   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
}
$buildInfoJson = ($buildInfo | ConvertTo-Json) + "`n"
[System.IO.File]::WriteAllText($buildInfoPath, $buildInfoJson, (New-Object System.Text.UTF8Encoding($false)))

Write-Host "`nRelease ready:"
Write-Host "  Installer:  $installer"
Write-Host "  Size:       $size bytes"
Write-Host "  SHA-256:    $hash"
Write-Host "  Checksums:  $sums"
Write-Host "  Build info: $buildInfoPath"
Write-Host "  SIGNED=$signedLabel"
