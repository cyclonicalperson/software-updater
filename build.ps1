<#
.SYNOPSIS
  Build Software Updater - Standard or Bundled-winget variant,
  one-directory (default) or one-file, optionally code-signed.

.EXAMPLE
  .\build.ps1                                  # Standard, one-dir, unsigned
  .\build.ps1 -Variant Bundled                 # + bundled winget payload
  .\build.ps1 -Variant Bundled -OneFile -Sign  # single signed .exe

.NOTES
  Variants:
    Standard  No bundled winget. For normal Windows 10 (1809+) / 11,
              which ship winget via inbox App Installer.
    Bundled   Includes bundled-winget\winget.exe (run
              scripts\fetch_bundled_winget.ps1 first if missing) for
              LTSC / Server / Store-less systems without winget.

  Signing (optional): set -Sign and provide a certificate either as
    $env:SU_SIGN_THUMBPRINT            (cert in the Windows store)
    $env:SU_SIGN_PFX + $env:SU_SIGN_PFX_PASSWORD
  A public-CA OV cert builds SmartScreen reputation gradually; an EV
  cert (or Azure Trusted Signing) is trusted immediately. A self-signed
  cert only silences warnings on machines that trust it.
#>
param(
    [ValidateSet('Standard','Bundled')][string]$Variant = 'Standard',
    [switch]$OneFile,
    [switch]$Sign
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

Write-Host "== Installing pinned build dependencies =="
$ErrorActionPreference = 'Continue'  # pip/PyInstaller write progress to stderr
python -m pip install -r requirements.txt -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed ($LASTEXITCODE)" }
$ErrorActionPreference = 'Stop'

if ($Variant -eq 'Bundled') {
    $env:SOFTWARE_UPDATER_BUNDLED_WINGET = '1'
    if (-not (Test-Path 'bundled-winget\winget.exe')) {
        Write-Host "== Fetching bundled winget payload =="
        & .\scripts\fetch_bundled_winget.ps1
    }
} else {
    $env:SOFTWARE_UPDATER_BUNDLED_WINGET = '0'
}
$env:SOFTWARE_UPDATER_ONEFILE = if ($OneFile) { '1' } else { '0' }

Write-Host "== Building $Variant variant (onefile=$OneFile) =="
$ErrorActionPreference = 'Continue'
python -m PyInstaller --noconfirm --clean software_updater.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
$ErrorActionPreference = 'Stop'

$name = if ($Variant -eq 'Bundled') { 'Software Updater (Bundled Winget)' } else { 'Software Updater' }
$exe  = if ($OneFile) { "dist\$name.exe" } else { "dist\$name\$name.exe" }
if (-not (Test-Path $exe)) { throw "Built executable not found: $exe" }

if ($Sign) {
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $signtool) { throw "signtool.exe not found - install the Windows SDK" }
    $signArgs = @('sign', '/fd', 'SHA256', '/tr', 'http://timestamp.digicert.com', '/td', 'SHA256')
    if ($env:SU_SIGN_THUMBPRINT) {
        $signArgs += @('/sha1', $env:SU_SIGN_THUMBPRINT)
    } elseif ($env:SU_SIGN_PFX) {
        $signArgs += @('/f', $env:SU_SIGN_PFX)
        if ($env:SU_SIGN_PFX_PASSWORD) { $signArgs += @('/p', $env:SU_SIGN_PFX_PASSWORD) }
    } else {
        throw "Signing requested but neither SU_SIGN_THUMBPRINT nor SU_SIGN_PFX is set"
    }
    & $signtool.FullName @signArgs $exe
    if ($LASTEXITCODE -ne 0) { throw "signtool failed ($LASTEXITCODE)" }
    & $signtool.FullName verify /pa $exe | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "signtool verification failed" }
    Write-Host "Signed: $exe"
} else {
    Write-Warning "Unsigned build - Windows SmartScreen will warn on other machines. Re-run with -Sign and a code-signing certificate to fix."
}
Write-Host "Done: $exe"
