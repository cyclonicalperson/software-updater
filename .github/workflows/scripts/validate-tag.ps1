# Checks that a release tag is well formed and matches APP_VERSION
param(
    [Parameter(Mandatory)][string]$Tag,
    [switch]$New,  # the tag must not exist on origin yet
    [switch]$AllowVersionMismatch  # a bump job will sync APP_VERSION to the tag
)
$ErrorActionPreference = 'Stop'

if ($Tag -notmatch '^v\d+\.\d+\.\d+$') { throw "Tag '$Tag' must look like v2.1.0" }

$match = Select-String -Path src/config.py -Pattern '^APP_VERSION = "([^"]+)"'
if (-not $match) { throw "APP_VERSION not found in src/config.py" }
$version = $match.Matches[0].Groups[1].Value
if (-not $AllowVersionMismatch -and $Tag -ne "v$version") {
    throw "Tag $Tag does not match APP_VERSION $version - bump src/config.py, software_updater.spec and pyproject.toml first (or enable the bump input)."
}

if ($New) {
    $existing = git ls-remote --tags origin "refs/tags/$Tag"
    if ($LASTEXITCODE -ne 0) { throw "git ls-remote failed ($LASTEXITCODE)" }
    if ($existing) { throw "Tag $Tag already exists on origin." }
}
Write-Host "Tag $Tag is valid"
