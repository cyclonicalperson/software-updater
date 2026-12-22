<#
.SYNOPSIS
  Package a one-directory build (dist\<Name>\) into a signed .msix.
  Strategic alternative to PyInstaller distribution: declared winget/
  App Installer dependency, clean install/uninstall, MSIX updates.
.EXAMPLE
  .\build.ps1                       # one-directory build first
  .\scripts\build-msix.ps1 -Sign    # pack + sign with $env:SU_SIGN_THUMBPRINT
.NOTES
  Publisher in the manifest must match the signing cert Subject
  (default CN=Arsenijevic Dev). Identity/version tokens come from
  src\config.py APP_VERSION. Requires the Windows SDK (makeappx/signtool).
#>
param(
    [string]$LayoutDir = 'dist\Software Updater',
    [string]$ExeName = 'Software Updater.exe',
    [string]$Publisher = 'CN=Arsenijevic Dev',
    [switch]$Sign
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path "$LayoutDir\$ExeName")) { throw "Layout not found: $LayoutDir\$ExeName (run .\build.ps1 first)" }

$makeappx = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
if (-not $makeappx) { throw "makeappx.exe not found - install the Windows SDK" }

$ver = (uv run --locked --directory src python -c "from config import APP_VERSION; print(APP_VERSION)").Trim()
$parts = $ver.Split('.') + @('0','0','0')
$quad = ($parts[0..3] -join '.')

$stage = Join-Path $env:TEMP "su-msix-stage"
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$stage\Assets" | Out-Null
Copy-Item "$LayoutDir\*" $stage -Recurse -Force
# the last frame in icon.ico is the 256px one
uv run --locked python -c "from PyQt6.QtCore import Qt; from PyQt6.QtGui import QImageReader; r=QImageReader('src/icon.ico'); r.jumpToImage(r.imageCount()-1); im=r.read(); assert all([im.scaled(s,s,transformMode=Qt.TransformationMode.SmoothTransformation).save(r'$stage/Assets/'+n) for s,n in [(50,'StoreLogo.png'),(150,'Square150x150Logo.png'),(44,'Square44x44Logo.png')]])"
if ($LASTEXITCODE -ne 0) { throw "creating the MSIX icons failed ($LASTEXITCODE)" }

$manifest = Get-Content packaging\AppxManifest.xml -Raw
$manifest = $manifest.Replace('__IDENTITY_NAME__', 'ArsenijevicDev.SoftwareUpdater').Replace('__PUBLISHER__', $Publisher).Replace('__VERSION__', $quad).Replace('__EXE_NAME__', $ExeName)
Set-Content "$stage\AppxManifest.xml" $manifest -Encoding UTF8

$out = "dist\SoftwareUpdater-$quad.msix"
& $makeappx.FullName pack /d $stage /p $out /o
if ($LASTEXITCODE -ne 0) { throw "makeappx failed ($LASTEXITCODE)" }

if ($Sign) {
    if (-not $env:SU_SIGN_THUMBPRINT) { throw "Set SU_SIGN_THUMBPRINT to sign the .msix" }
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
        Sort-Object FullName -Descending | Select-Object -First 1
    & $signtool.FullName sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /sha1 $env:SU_SIGN_THUMBPRINT $out
    if ($LASTEXITCODE -ne 0) { throw "signtool failed ($LASTEXITCODE)" }
}
Write-Host "MSIX: $out (version $quad)"
