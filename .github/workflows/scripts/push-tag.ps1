# Creates an annotated tag on the checked out commit and pushes it, using $env:GH_TOKEN
param([Parameter(Mandatory)][string]$Tag)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

gh auth setup-git
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git tag -a $Tag -m "Software Updater $Tag"
git push origin "refs/tags/$Tag"
