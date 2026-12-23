<#
.SYNOPSIS
  Optional (build-time only): downloads Microsoft's official winget
  MSIX bundle, extracts the x64 app into src\bundled-winget\, which the
  PyInstaller spec then packages next to the app.

.NOTES
  * Run BEFORE `.\build.ps1 -Variant Bundled`. src\bundled-winget\ is
    gitignored - never commit the binaries (the bundle is ~219 MB).
  * winget is normally part of Windows (App Installer); the app uses
    the system winget first-class and only falls back to the bundled
    copy. The extracted AppX winget.exe may still need the usual
    VCLibs / WindowsAppRuntime dependencies present on a normal
    Windows 10 1809+ / 11 machine. If the bundled copy fails
    `winget.exe --version`, the app automatically uses system winget.
  * Pinned to winget-cli v1.30.320 with SHA-256 verification so a
    re-run always produces the same payload.
#>
$ErrorActionPreference = 'Stop'
$Version  = 'v1.30.320'
$Asset    = 'Microsoft.DesktopAppInstaller_8wekyb3d8bbwe.msixbundle'
$Sha256   = 'b2e5161a4e767b18965712a709ddb1b9c01e277a315deb0e125637fa2e627a3c'
$Url      = "https://github.com/microsoft/winget-cli/releases/download/$Version/$Asset"

$root   = Split-Path -Parent $PSScriptRoot
$dest   = Join-Path $root 'src\bundled-winget'
$tmp    = Join-Path ([System.IO.Path]::GetTempPath()) "su-winget-$Version"
New-Item -ItemType Directory -Force $tmp, $dest | Out-Null

$msix = Join-Path $tmp $Asset
if (-not (Test-Path $msix)) {
    Write-Host "Downloading $Url ..."
    Invoke-WebRequest $Url -OutFile $msix
}
$hash = (Get-FileHash $msix -Algorithm SHA256).Hash.ToLower()
if ($hash -ne $Sha256) { throw "SHA-256 mismatch: $hash (expected $Sha256)" }

$bundleDir = Join-Path $tmp 'bundle'
Expand-Archive $msix -DestinationPath $bundleDir -Force
$appMsix = Get-ChildItem $bundleDir -Recurse -Filter '*_x64_*.msix' | Select-Object -First 1
if (-not $appMsix) { throw "No x64 .msix found inside the bundle" }

Expand-Archive $appMsix.FullName -DestinationPath $dest -Force
if (-not (Test-Path (Join-Path $dest 'winget.exe'))) { throw "winget.exe missing after extraction" }

Write-Host "Bundled winget extracted to $dest"
& (Join-Path $dest 'winget.exe') --version
Write-Host "Now build with: .\build.ps1 -Variant Bundled"
