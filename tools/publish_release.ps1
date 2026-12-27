<#
.SYNOPSIS
Preflights the release build, ensures the GitHub repository exists with its
homepage and topics, pushes the public branch and tag, and creates (or
publishes, with -Publish) the GitHub release with the installer and SHA256SUMS.

.DESCRIPTION
Authentication uses the saved Git Credential Manager login for github.com.
The token is read in memory with `git credential fill` and is never printed or
written to disk. Without -Publish the release stays a draft for owner review.
Use -Publish only after explicit owner approval.
#>
param(
    [string]$Tag = "v1.4.0",
    [string]$Owner = "solai577",
    [string]$Repo = "timearc",
    [switch]$Publish,
    [switch]$SkipPush,
    [switch]$PreflightOnly
)

$ErrorActionPreference = "Stop"
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

function Invoke-Git {
    param(
        [string]$RepoPath,
        [string[]]$Arguments,
        [switch]$Quiet
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($Quiet) {
            $out = @(& git -C $RepoPath @Arguments 2>$null)
        } else {
            $out = @(& git -C $RepoPath @Arguments)
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $text = @($out | ForEach-Object { [string]$_ })
    return [pscustomobject]@{ ExitCode = $code; Lines = $text; Text = ($text -join "`n") }
}

function Read-WebResponse {
    param([System.Net.WebResponse]$Response)
    $status = [int]$Response.StatusCode
    $reader = New-Object System.IO.StreamReader($Response.GetResponseStream(), [System.Text.Encoding]::UTF8)
    try { $text = $reader.ReadToEnd() } finally { $reader.Close() }
    $Response.Close()
    $json = $null
    if ($null -ne $text -and $text.Trim().Length -gt 0) {
        try { $json = $text | ConvertFrom-Json } catch { $json = $null }
    }
    return [pscustomobject]@{ Status = $status; Text = $text; Json = $json }
}

function Invoke-GitHubRequest {
    param(
        [string]$Method,
        [string]$Uri,
        [string]$Token,
        [string]$Body = $null
    )
    $req = [System.Net.HttpWebRequest]::Create($Uri)
    $req.Method = $Method
    $req.UserAgent = "TimeArc-release"
    $req.Accept = "application/vnd.github+json"
    $req.Headers["Authorization"] = "Bearer $Token"
    $req.Headers["X-GitHub-Api-Version"] = "2022-11-28"
    $req.Timeout = 60000
    $req.ReadWriteTimeout = 60000
    $req.ServicePoint.Expect100Continue = $false
    $req.AllowAutoRedirect = $false
    if ($null -ne $Body -and $Body.Length -gt 0) {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Body)
        $req.ContentType = "application/json"
        $req.ContentLength = $bytes.Length
        $stream = $req.GetRequestStream()
        try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Close() }
    }
    $resp = $null
    try {
        $resp = $req.GetResponse()
    } catch [System.Net.WebException] {
        if ($null -eq $_.Exception.Response) { throw }
        $resp = $_.Exception.Response
    }
    return Read-WebResponse -Response $resp
}

function Send-GitHubAsset {
    param(
        [string]$Uri,
        [string]$Token,
        [string]$FilePath
    )
    $fi = Get-Item -LiteralPath $FilePath
    $req = [System.Net.HttpWebRequest]::Create($Uri)
    $req.Method = "POST"
    $req.UserAgent = "TimeArc-release"
    $req.Accept = "application/vnd.github+json"
    $req.Headers["Authorization"] = "Bearer $Token"
    $req.Headers["X-GitHub-Api-Version"] = "2022-11-28"
    $req.ContentType = "application/octet-stream"
    $req.Timeout = 600000
    $req.ReadWriteTimeout = 600000
    $req.ServicePoint.Expect100Continue = $false
    $req.AllowWriteStreamBuffering = $false
    $req.AllowAutoRedirect = $false
    $req.ContentLength = $fi.Length
    $source = [System.IO.File]::OpenRead($fi.FullName)
    try {
        $stream = $req.GetRequestStream()
        try {
            $buffer = New-Object byte[] (262144)
            while (($read = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
                $stream.Write($buffer, 0, $read)
            }
        } finally { $stream.Close() }
    } finally { $source.Close() }
    $resp = $null
    try {
        $resp = $req.GetResponse()
    } catch [System.Net.WebException] {
        if ($null -eq $_.Exception.Response) { throw }
        $resp = $_.Exception.Response
    }
    return Read-WebResponse -Response $resp
}

function Get-GitHubToken {
    $request = "protocol=https`nhost=github.com`n`n"
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $lines = @($request | & git credential fill)
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($code -ne 0) {
        throw "git credential fill failed with exit code $code. Sign in with Git Credential Manager and retry."
    }
    $password = $null
    foreach ($line in $lines) {
        if ($line -is [string] -and $line.StartsWith("password=")) {
            $password = $line.Substring(9)
        }
    }
    if ([string]::IsNullOrEmpty($password)) {
        throw "git credential fill returned no credential for github.com."
    }
    return $password
}

function Invoke-Preflight {
    if ($Tag -notmatch '^v(\d+\.\d+\.\d+)$') {
        throw "Tag must look like v1.4.0 (got '$Tag')."
    }
    $script:Version = $Matches[1]

    $pathsPy = Join-Path $Root "desktop\paths.py"
    if (-not (Test-Path -LiteralPath $pathsPy -PathType Leaf)) { throw "desktop/paths.py was not found under $Root" }
    $pathsText = [System.IO.File]::ReadAllText($pathsPy, [System.Text.Encoding]::UTF8)
    $m = [regex]::Match($pathsText, '(?m)^\s*VERSION\s*=\s*["'']([^"'']+)["'']')
    if (-not $m.Success) { throw "Could not read VERSION from desktop/paths.py" }
    $codeVersion = $m.Groups[1].Value
    if ($codeVersion -ne $Version) {
        throw "Version mismatch: tag $Tag is $Version but desktop/paths.py VERSION is $codeVersion."
    }
    Write-Host ("Preflight: tag {0} matches desktop/paths.py VERSION {1}" -f $Tag, $codeVersion)

    $script:InstallerName = "TimeArcSetup-$Version.exe"
    $releaseDir = Join-Path $Root "release"
    $script:InstallerPath = Join-Path $releaseDir $InstallerName
    $script:SumsPath = Join-Path $releaseDir "SHA256SUMS.txt"
    $buildInfoPath = Join-Path $releaseDir "build-info.json"
    $script:NotesPath = Join-Path $Root ("docs\RELEASE-$Version.md")
    foreach ($p in @($InstallerPath, $SumsPath, $buildInfoPath, $NotesPath)) {
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "Missing required release file: $p" }
    }

    $installerItem = Get-Item -LiteralPath $InstallerPath
    $installerHash = (Get-FileHash -LiteralPath $InstallerPath -Algorithm SHA256).Hash.ToLowerInvariant()

    $sumsText = [System.IO.File]::ReadAllText($SumsPath, [System.Text.Encoding]::UTF8)
    $sumsHash = $null
    foreach ($line in ($sumsText -split "\r?\n")) {
        $lm = [regex]::Match($line.Trim(), '^([0-9a-fA-F]{64})\s+\*?(.+)$')
        if ($lm.Success -and $lm.Groups[2].Value.Trim() -eq $InstallerName) {
            $sumsHash = $lm.Groups[1].Value.ToLowerInvariant()
        }
    }
    if (-not $sumsHash) { throw "SHA256SUMS.txt has no line for $InstallerName." }

    $info = [System.IO.File]::ReadAllText($buildInfoPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    if ([string]$info.version -ne $Version) { throw "build-info.json version '$($info.version)' does not match $Version." }
    if ([string]$info.installer -ne $InstallerName) { throw "build-info.json installer '$($info.installer)' does not match $InstallerName." }
    if ([long]$info.size -ne [long]$installerItem.Length) { throw "build-info.json size $($info.size) does not match installer length $($installerItem.Length)." }
    $infoSha = ([string]$info.sha256).ToLowerInvariant()
    $infoExeSha = ([string]$info.exe_sha256).ToLowerInvariant()
    if ($infoSha -ne $installerHash -or $sumsHash -ne $installerHash) {
        throw "SHA-256 mismatch: installer $installerHash, SHA256SUMS.txt $sumsHash, build-info.json $infoSha."
    }
    if ($infoExeSha -notmatch '^[0-9a-f]{64}$') { throw "build-info.json exe_sha256 is not a SHA-256 hex digest." }
    $signedText = "no"
    if ($info.signed -eq $true) { $signedText = "yes" }
    Write-Host ("Preflight: {0} {1} bytes sha256 {2}" -f $InstallerName, $installerItem.Length, $installerHash)
    Write-Host ("Preflight: SHA256SUMS.txt and build-info.json match; exe_sha256 {0}" -f $infoExeSha)
    Write-Host ("SIGNED={0}" -f $signedText)

    $script:BranchName = "public-$Version"
    $refs = Invoke-Git -RepoPath $Root -Arguments @("show-ref") -Quiet
    if ($refs.ExitCode -ne 0) { throw "git show-ref failed." }
    $branchRef = $null
    $tagRef = $null
    $branchNeedle = " refs/heads/" + $BranchName
    $tagNeedle = " refs/tags/" + $Tag
    foreach ($line in $refs.Lines) {
        if ($line.EndsWith($branchNeedle)) { $branchRef = ($line -split "\s+")[0] }
        if ($line.EndsWith($tagNeedle)) { $tagRef = ($line -split "\s+")[0] }
    }
    if (-not $branchRef) { throw "Public branch $BranchName was not found." }
    if (-not $tagRef) { throw "Tag $Tag was not found." }
    $peeled = Invoke-Git -RepoPath $Root -Arguments @("rev-parse", "--verify", ($tagRef + "^{commit}")) -Quiet
    if ($peeled.ExitCode -ne 0) { throw "Tag $Tag does not resolve to a commit." }
    $branchSha = $branchRef
    $tagSha = $peeled.Text.Trim()
    if ($branchSha -ne $tagSha) {
        throw "Tag $Tag points to $tagSha but $BranchName is $branchSha. Move the tag to the final public commit before pushing."
    }
    Write-Host ("Preflight: branch {0} and tag {1} both at {2}" -f $BranchName, $Tag, $branchSha.Substring(0, 12))
}

$Root = Split-Path -Parent $PSScriptRoot
$Version = ""
$InstallerName = ""
$InstallerPath = ""
$SumsPath = ""
$NotesPath = ""
$BranchName = ""
$exitCode = 0

try {
    Invoke-Preflight
    if ($PreflightOnly) {
        Write-Host "PreflightOnly: stopping before any network call."
        return
    }

    $token = Get-GitHubToken
    if ([string]::IsNullOrEmpty([string]$token)) { throw "No GitHub token available in memory." }
    Write-Host "GitHub credential acquired from git credential fill (in memory, not shown)."

    $apiBase = "https://api.github.com"
    $repoUri = "$apiBase/repos/$Owner/$Repo"
    $homepage = "https://$Owner.github.io/$Repo/"
    $description = "Private, local-first screen time tracker for Windows"

    $repoResp = Invoke-GitHubRequest -Method "GET" -Uri $repoUri -Token ([string]$token)
    if ($repoResp.Status -eq 404) {
        $createBody = (@{
            name = $Repo
            description = $description
            homepage = $homepage
            private = $false
            has_issues = $true
            license_template = "mit"
        } | ConvertTo-Json -Compress -Depth 4)
        $created = Invoke-GitHubRequest -Method "POST" -Uri "$apiBase/user/repos" -Token ([string]$token) -Body $createBody
        if ($created.Status -ne 201) {
            Write-Host ("Create repository failed: HTTP " + $created.Status)
            if (-not [string]::IsNullOrEmpty($created.Text)) { Write-Host $created.Text }
            throw "Could not create repository $Owner/$Repo."
        }
        Write-Host ("Repository created: {0} (private={1})" -f $created.Json.full_name, $created.Json.private)
    } elseif ($repoResp.Status -eq 200) {
        Write-Host ("Repository exists: {0} (private={1})" -f $repoResp.Json.full_name, $repoResp.Json.private)
    } else {
        Write-Host ("Read repository failed: HTTP " + $repoResp.Status)
        if (-not [string]::IsNullOrEmpty($repoResp.Text)) { Write-Host $repoResp.Text }
        throw "Could not read repository $Owner/$Repo."
    }

    $topicsBody = (@{
        names = @("screen-time", "windows", "productivity", "privacy", "local-first", "time-tracking", "webview2", "python")
    } | ConvertTo-Json -Compress -Depth 4)
    $topicsResp = Invoke-GitHubRequest -Method "PUT" -Uri "$repoUri/topics" -Token ([string]$token) -Body $topicsBody
    if ($topicsResp.Status -ne 200) {
        Write-Host ("Set topics failed: HTTP " + $topicsResp.Status)
        if (-not [string]::IsNullOrEmpty($topicsResp.Text)) { Write-Host $topicsResp.Text }
        throw "Could not set repository topics."
    }
    Write-Host ("Topics set: " + (@($topicsResp.Json.names) -join ", "))

    $patchBody = (@{ description = $description; homepage = $homepage } | ConvertTo-Json -Compress -Depth 4)
    $patchResp = Invoke-GitHubRequest -Method "PATCH" -Uri $repoUri -Token ([string]$token) -Body $patchBody
    if ($patchResp.Status -ne 200) {
        Write-Host ("Update repository failed: HTTP " + $patchResp.Status)
        if (-not [string]::IsNullOrEmpty($patchResp.Text)) { Write-Host $patchResp.Text }
        throw "Could not update repository description/homepage."
    }
    Write-Host ("Repository homepage set: " + $patchResp.Json.homepage)

    if ($SkipPush) {
        Write-Host "SkipPush: not pushing main or tag."
    } else {
        $remoteUrl = "https://github.com/$Owner/$Repo.git"
        $remotes = Invoke-Git -RepoPath $Root -Arguments @("remote") -Quiet
        $hasOrigin = $false
        foreach ($name in $remotes.Lines) {
            if ($name.Trim() -eq "origin") { $hasOrigin = $true }
        }
        if (-not $hasOrigin) {
            $r = Invoke-Git -RepoPath $Root -Arguments @("remote", "add", "origin", $remoteUrl)
            if ($r.ExitCode -ne 0) { throw "git remote add origin failed: $($r.Text)" }
        } else {
            $cur = Invoke-Git -RepoPath $Root -Arguments @("remote", "get-url", "origin") -Quiet
            if ($cur.ExitCode -eq 0 -and $cur.Text.Trim() -ne $remoteUrl) {
                $r = Invoke-Git -RepoPath $Root -Arguments @("remote", "set-url", "origin", $remoteUrl)
                if ($r.ExitCode -ne 0) { throw "git remote set-url origin failed: $($r.Text)" }
            }
        }

        Write-Host ("Pushing {0} to origin main and tag {1} ..." -f $BranchName, $Tag)
        $mainPush = Invoke-Git -RepoPath $Root -Arguments @("push", "-u", "origin", ($BranchName + ":main"))
        if ($mainPush.ExitCode -ne 0) {
            $replaced = $false
            $ls = Invoke-Git -RepoPath $Root -Arguments @("ls-remote", "origin", "refs/heads/main") -Quiet
            $remoteMain = ""
            if ($ls.ExitCode -eq 0 -and $ls.Lines.Count -gt 0) {
                $remoteMain = (($ls.Lines[0] -split "\s+")[0]).Trim()
            }
            if ($remoteMain -match '^[0-9a-f]{40,64}$') {
                $cResp = Invoke-GitHubRequest -Method "GET" -Uri "$repoUri/commits/$remoteMain" -Token ([string]$token)
                if ($cResp.Status -eq 200 -and $null -ne $cResp.Json) {
                    $c = $cResp.Json
                    $parentCount = @($c.parents).Count
                    $fileNames = (@($c.files) | ForEach-Object { [string]$_.filename }) -join ","
                    if ($parentCount -eq 0 -and [string]$c.commit.message -eq "Initial commit" -and [string]$c.commit.committer.name -eq "GitHub" -and $fileNames -eq "LICENSE") {
                        Write-Host ("main holds GitHub's auto-generated initial commit {0} (LICENSE only); replacing it with {1}." -f $remoteMain.Substring(0, 12), $BranchName)
                        $mainPush = Invoke-Git -RepoPath $Root -Arguments @("push", "-u", "--force", "origin", ($BranchName + ":main"))
                        $replaced = ($mainPush.ExitCode -eq 0)
                    }
                }
            }
            if (-not $replaced) { throw "git push main failed (exit $($mainPush.ExitCode))." }
        }
        $tagPush = Invoke-Git -RepoPath $Root -Arguments @("push", "origin", $Tag)
        if ($tagPush.ExitCode -ne 0) { throw "git push $Tag failed (exit $($tagPush.ExitCode))." }
        Write-Host ("Pushed {0} -> origin main and tag {1}" -f $BranchName, $Tag)
    }

    $release = $null
    $relResp = Invoke-GitHubRequest -Method "GET" -Uri "$repoUri/releases/tags/$Tag" -Token ([string]$token)
    if ($relResp.Status -eq 404) {
        $notes = [System.IO.File]::ReadAllText($NotesPath, [System.Text.Encoding]::UTF8)
        $relBody = (@{
            tag_name = $Tag
            name = "TimeArc $Version"
            body = $notes
            draft = $true
            prerelease = $false
        } | ConvertTo-Json -Compress -Depth 4)
        $createdRel = Invoke-GitHubRequest -Method "POST" -Uri "$repoUri/releases" -Token ([string]$token) -Body $relBody
        if ($createdRel.Status -ne 201) {
            Write-Host ("Create release failed: HTTP " + $createdRel.Status)
            if (-not [string]::IsNullOrEmpty($createdRel.Text)) { Write-Host $createdRel.Text }
            throw "Could not create the draft release for $Tag."
        }
        $release = $createdRel.Json
        Write-Host ("Draft release created: id={0} tag={1} name={2}" -f $release.id, $release.tag_name, $release.name)
    } elseif ($relResp.Status -eq 200) {
        $release = $relResp.Json
        Write-Host ("Release exists: id={0} tag={1} draft={2}" -f $release.id, $release.tag_name, $release.draft)
    } else {
        Write-Host ("Read release failed: HTTP " + $relResp.Status)
        if (-not [string]::IsNullOrEmpty($relResp.Text)) { Write-Host $relResp.Text }
        throw "Could not read the release for tag $Tag."
    }

    $existingNames = @()
    if ($null -ne $release.assets) {
        $existingNames = @($release.assets | ForEach-Object { [string]$_.name })
    }
    $assetFiles = @(
        @{ Name = $InstallerName; Path = $InstallerPath },
        @{ Name = "SHA256SUMS.txt"; Path = $SumsPath }
    )
    foreach ($asset in $assetFiles) {
        if ($existingNames -contains $asset.Name) {
            Write-Host ("Asset already present, skipping: " + $asset.Name)
            continue
        }
        $uploadUri = "https://uploads.github.com/repos/$Owner/$Repo/releases/$($release.id)/assets?name=" + [System.Uri]::EscapeDataString($asset.Name)
        Write-Host ("Uploading asset: {0} ({1} bytes) ..." -f $asset.Name, (Get-Item -LiteralPath $asset.Path).Length)
        $up = Send-GitHubAsset -Uri $uploadUri -Token ([string]$token) -FilePath $asset.Path
        if ($up.Status -ne 201) {
            Write-Host ("Upload failed for {0}: HTTP {1}" -f $asset.Name, $up.Status)
            if (-not [string]::IsNullOrEmpty($up.Text)) { Write-Host $up.Text }
            throw "Asset upload failed: $($asset.Name). Re-run the script to resume missing assets."
        }
        Write-Host ("Uploaded asset: {0} ({1} bytes, state={2}) {3}" -f $up.Json.name, $up.Json.size, $up.Json.state, $up.Json.browser_download_url)
    }

    $fresh = Invoke-GitHubRequest -Method "GET" -Uri "$repoUri/releases/$($release.id)" -Token ([string]$token)
    if ($fresh.Status -eq 200) { $release = $fresh.Json }

    if ($Publish) {
        if ($release.draft -ne $true) {
            Write-Host ("Release is already published (draft=false): {0}" -f $release.html_url)
        } else {
            $pubBody = (@{ draft = $false; make_latest = "true" } | ConvertTo-Json -Compress -Depth 4)
            $pub = Invoke-GitHubRequest -Method "PATCH" -Uri "$repoUri/releases/$($release.id)" -Token ([string]$token) -Body $pubBody
            if ($pub.Status -ne 200) {
                Write-Host ("Publish release failed: HTTP " + $pub.Status)
                if (-not [string]::IsNullOrEmpty($pub.Text)) { Write-Host $pub.Text }
                throw "Could not publish release $Tag."
            }
            $release = $pub.Json
            Write-Host ("Release published: {0} (draft={1}, published_at={2})" -f $release.html_url, $release.draft, $release.published_at)
        }
    } else {
        if ($release.draft -eq $true) {
            Write-Host ("Draft only (no -Publish flag): {0}" -f $release.html_url)
        } else {
            Write-Host ("Release is already published: {0}" -f $release.html_url)
        }
    }

    $assetList = @()
    if ($null -ne $release.assets) {
        $assetList = @($release.assets | ForEach-Object { "{0} ({1} bytes)" -f $_.name, $_.size })
    }
    Write-Host ("Release id={0} tag={1} draft={2} assets: {3}" -f $release.id, $release.tag_name, $release.draft, ($assetList -join ", "))
    Write-Host ("Release URL: " + $release.html_url)
} catch {
    Write-Host ("ERROR: " + $_.Exception.Message)
    $exitCode = 1
}

exit $exitCode
