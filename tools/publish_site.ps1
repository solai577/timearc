<#
.SYNOPSIS
Copies site/ into a throwaway git repository, pushes it to the GitHub Pages
branch and enables or updates GitHub Pages through the REST API.

.DESCRIPTION
Authentication uses the saved Git Credential Manager login for github.com.
The token is read in memory with `git credential fill` and is never printed or
written to disk. Use -DryRun to only build the throwaway commit locally.
#>
param(
    [string]$Owner = "solai577",
    [string]$Repo = "timearc",
    [string]$Branch = "gh-pages",
    [switch]$DryRun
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
    $status = [int]$resp.StatusCode
    $reader = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
    try { $text = $reader.ReadToEnd() } finally { $reader.Close() }
    $resp.Close()
    $json = $null
    if ($null -ne $text -and $text.Trim().Length -gt 0) {
        try { $json = $text | ConvertFrom-Json } catch { $json = $null }
    }
    return [pscustomobject]@{ Status = $status; Text = $text; Json = $json }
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

function Write-ApiFailure {
    param([string]$What, [int]$Status, [string]$Text)
    Write-Host ("{0} failed: HTTP {1}" -f $What, $Status)
    if (-not [string]::IsNullOrEmpty($Text)) {
        Write-Host $Text
    }
    Write-Host ("Manual fallback: open https://github.com/{0}/{1}/settings/pages and set Source to 'Deploy from a branch', branch '{2}', folder '/ (root)', then Save." -f $Owner, $Repo, $Branch)
}

$Root = Split-Path -Parent $PSScriptRoot
$SiteDir = Join-Path $Root "site"
$IndexPath = Join-Path $SiteDir "index.html"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("timearc-publish-site-" + $stamp + "-" + $PID)
$exitCode = 0
$keepTemp = [bool]$DryRun

try {
    if (-not (Test-Path -LiteralPath $IndexPath -PathType Leaf)) {
        throw "site/index.html was not found at $SiteDir"
    }

    New-Item -ItemType Directory -Path $temp -Force | Out-Null
    $r = Invoke-Git -RepoPath $temp -Arguments @("init", "-q")
    if ($r.ExitCode -ne 0) { throw "git init failed in the throwaway directory: $($r.Text)" }

    Get-ChildItem -LiteralPath $SiteDir -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $temp -Recurse -Force
    }
    if (-not (Test-Path -LiteralPath (Join-Path $temp ".nojekyll") -PathType Leaf)) {
        throw "The site copy is missing .nojekyll"
    }

    $r = Invoke-Git -RepoPath $temp -Arguments @("add", "-A")
    if ($r.ExitCode -ne 0) { throw "git add failed in the throwaway directory: $($r.Text)" }
    $r = Invoke-Git -RepoPath $temp -Arguments @("-c", "user.name=TimeArc Release", "-c", "user.email=solai577@users.noreply.github.com", "commit", "-q", "-m", "Publish TimeArc site $stamp")
    if ($r.ExitCode -ne 0) { throw "git commit failed in the throwaway directory: $($r.Text)" }
    $commit = (Invoke-Git -RepoPath $temp -Arguments @("rev-parse", "--short", "HEAD") -Quiet).Text.Trim()
    Write-Host ("Site commit: {0} (from {1})" -f $commit, $SiteDir)

    if ($DryRun) {
        Write-Host ("DRYRUN: committed locally in {0}; nothing pushed and the GitHub API was not called." -f $temp)
        return
    }

    $remoteUrl = "https://github.com/{0}/{1}.git" -f $Owner, $Repo
    Write-Host ("Pushing site to {0} branch {1} ..." -f $remoteUrl, $Branch)
    $r = Invoke-Git -RepoPath $temp -Arguments @("push", "--force", $remoteUrl, ("HEAD:refs/heads/" + $Branch))
    if ($r.ExitCode -ne 0) { throw "git push to $Owner/$Repo branch $Branch failed (exit $($r.ExitCode))" }
    $keepTemp = $false
    Write-Host ("Pushed {0} to {1}/{2} branch {3}" -f $commit, $Owner, $Repo, $Branch)

    $token = Get-GitHubToken
    if ([string]::IsNullOrEmpty([string]$token)) { throw "No GitHub token available in memory." }
    Write-Host "GitHub credential acquired from git credential fill (in memory, not shown)."

    $pagesUri = "https://api.github.com/repos/{0}/{1}/pages" -f $Owner, $Repo
    $body = (@{ source = @{ branch = $Branch; path = "/" } } | ConvertTo-Json -Compress -Depth 4)

    $current = Invoke-GitHubRequest -Method "GET" -Uri $pagesUri -Token ([string]$token)
    $result = $null
    $action = $null
    if ($current.Status -eq 200) {
        $existingUrl = $null
        if ($null -ne $current.Json) { $existingUrl = $current.Json.html_url }
        Write-Host ("Pages already enabled: {0}; updating source branch." -f $existingUrl)
        $result = Invoke-GitHubRequest -Method "PUT" -Uri $pagesUri -Token ([string]$token) -Body $body
        $action = "PUT"
    } elseif ($current.Status -eq 404) {
        $result = Invoke-GitHubRequest -Method "POST" -Uri $pagesUri -Token ([string]$token) -Body $body
        $action = "POST"
        if ($result.Status -eq 409) {
            $result = Invoke-GitHubRequest -Method "PUT" -Uri $pagesUri -Token ([string]$token) -Body $body
            $action = "PUT (after 409 on POST)"
        }
    } else {
        Write-ApiFailure -What "Reading Pages settings" -Status $current.Status -Text $current.Text
        throw "Pages API GET returned HTTP $($current.Status)"
    }

    if ($result.Status -lt 200 -or $result.Status -ge 300) {
        Write-ApiFailure -What ("Pages API " + $action) -Status $result.Status -Text $result.Text
        throw "Pages API $action returned HTTP $($result.Status)"
    }

    $pagesUrl = "https://{0}.github.io/{1}/" -f $Owner, $Repo
    $statusText = "queued"
    if ($null -ne $result.Json -and $null -ne $result.Json.status) { $statusText = [string]$result.Json.status }
    Write-Host ("Pages {0} OK: HTTP {1}, status {2}" -f $action, $result.Status, $statusText)
    Write-Host ("Pages URL: {0}" -f $pagesUrl)
} catch {
    Write-Host ("ERROR: " + $_.Exception.Message)
    $exitCode = 1
} finally {
    if (-not $keepTemp -and (Test-Path -LiteralPath $temp)) {
        Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

exit $exitCode
