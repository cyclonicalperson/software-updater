<#
.SYNOPSIS
  Interactive release helper: prompts for version + tag message,
  verifies a clean `main`, optionally runs tests, then creates and
  pushes an annotated `vX.Y.Z` tag -- which triggers the Release
  workflow and its draft GitHub Release.

.EXAMPLE
  .\scripts\release.ps1                        # prompts for everything
  .\scripts\release.ps1 -Version 2.1.0         # prompt only for message
  .\scripts\release.ps1 -Version 2.1.0 -Message "Software Updater 2.1.0" -DryRun
#>
param(
    [string]$Version = '',
    [string]$Message = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not $Version) {
    $current = (uv run --locked --directory src python -c "from config import APP_VERSION; print(APP_VERSION)").Trim()
    $Version = Read-Host "Version to release (current APP_VERSION=$current)"
}
$Version = $Version.Trim().TrimStart('v')
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version '$Version' must look like 2.1.0" }
$tag = "v$Version"

if (-not $Message) {
    $Message = Read-Host "Tag message [Software Updater $Version]"
    if (-not $Message) { $Message = "Software Updater $Version" }
}

Write-Host "Tag:    $tag"
Write-Host "Message: $Message"
if ($DryRun) {
    Write-Host "(dry run - no changes will be made)"
    Write-Host "Would run tests, then: git tag -a $tag -m `"$Message`" ; git push origin $tag"
    return
}

function Invoke-Git {
    param([string[]]$GitArgs)
    $ErrorActionPreference = 'Continue'
    & git @GitArgs
    $rc = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($rc -ne 0) { throw "git $($GitArgs -join ' ') failed ($rc)" }
}

$ErrorActionPreference = 'Continue'
$branch = (& git branch --show-current).Trim()
$dirty = (& git status --porcelain)
$ErrorActionPreference = 'Stop'
if ($branch -ne 'main') { throw "Switch to main first (currently on '$branch')" }
if ($dirty) {
    Write-Host $dirty
    throw "Working tree is not clean - commit or stash first."
}
if (git tag -l $tag) { throw "Tag $tag already exists locally." }

Write-Host "Pulling latest main..."
Invoke-Git @('pull', '--ff-only', 'origin', 'main')

$runTests = Read-Host "Run tests first? [Y/n]"
if ($runTests -notmatch '^[nN]') {
    Write-Host "Running tests..."
    $env:QT_QPA_PLATFORM = 'offscreen'
    $ErrorActionPreference = 'Continue'
    uv run --locked pytest -q
    $rc = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($rc -ne 0) { throw "Tests failed - not tagging." }
}

Write-Host "Creating and pushing tag $tag ..."
Invoke-Git @('tag', '-a', $tag, '-m', $Message)
Invoke-Git @('push', 'origin', $tag)

$remote = (& git remote get-url origin).Trim()
if ($remote -match 'github\.com[:/](.+?)(\.git)?$') {
    $slug = $Matches[1]
    Write-Host ""
    Write-Host "Tag pushed. Watch the Release workflow, then review and publish the draft release:"
    Write-Host "  https://github.com/$slug/actions"
    Write-Host "  https://github.com/$slug/releases"
}
