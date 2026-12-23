# Creates the GitHub release (a draft unless -Publish) from release-notes.md and the assets
param(
    [Parameter(Mandatory)][string]$Tag,
    [Parameter(Mandatory)][string]$AssetsDir,
    [switch]$Publish
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$notes = Join-Path ([IO.Path]::GetTempPath()) 'release-notes.md'
(Get-Content (Join-Path $PSScriptRoot 'release-notes.md') -Raw).Replace('{{TAG}}', $Tag) | Set-Content $notes

$options = @('--verify-tag', '--title', $Tag, '--notes-file', $notes, '--generate-notes')
if (-not $Publish) { $options += '--draft' }
gh release create $Tag @options (Get-ChildItem $AssetsDir -File).FullName
