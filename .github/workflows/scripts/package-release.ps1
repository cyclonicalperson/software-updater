# Turns the downloaded build artifacts into release assets plus SHA256SUMS.txt.
# The one-file build ships as a plain .exe, the folder builds as zips.
param(
    [Parameter(Mandatory)][string]$Tag,
    [Parameter(Mandatory)][string]$ArtifactsDir,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'

New-Item -ItemType Directory -Force $OutDir | Out-Null
$artifacts = @(Get-ChildItem $ArtifactsDir -Directory)
if ($artifacts.Count -ne 4) { throw "Expected 4 build artifacts, found $($artifacts.Count): $($artifacts.Name -join ', ')" }

foreach ($artifact in $artifacts) {
    if ($artifact.Name -like '*onefile*') {
        $exe = Get-ChildItem $artifact.FullName -Recurse -File -Filter *.exe | Select-Object -First 1
        if (-not $exe) { throw "No .exe in $($artifact.Name)" }
        # GitHub turns spaces in asset names into dots, so use dots to match SHA256SUMS.txt
        Copy-Item $exe.FullName (Join-Path $OutDir "Software.Updater-$Tag.exe")
        continue
    }
    $flavor = switch -Wildcard ($artifact.Name) {
        '*Bundled*' { 'Bundled-winget'; break }
        '*Windows10*' { 'Standard-Windows10'; break }
        default { 'Standard' }
    }
    Compress-Archive -Path "$($artifact.FullName)/*" -DestinationPath (Join-Path $OutDir "Software-Updater-$Tag-$flavor-win64.zip")
}

$sums = Get-ChildItem $OutDir -File | ForEach-Object {
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $($_.Name)"
}
Set-Content (Join-Path $OutDir 'SHA256SUMS.txt') $sums -Encoding ascii
$sums
