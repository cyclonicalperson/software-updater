<#
.SYNOPSIS
  Optional (one-time, requires an admin PowerShell): registers a
  highest-privileges scheduled task that runs Software Updater's
  --elevated-runner. After this, updates that need elevation can be
  queued silently with no UAC prompt each time.
  Remove with: Unregister-ScheduledTask -TaskName 'Software Updater Elevated Helper'
.EXAMPLE
  .\scripts\register_elevated_helper.ps1 -ExePath "C:\Apps\Software Updater\Software Updater.exe"
  .\scripts\register_elevated_helper.ps1 -ExePath (Resolve-Path .\src\gui.py) -PythonPath (Resolve-Path .\.venv\Scripts\pythonw.exe)
#>
param(
    [Parameter(Mandatory=$true)][string]$ExePath,
    [string]$PythonPath = ''
)
$ErrorActionPreference = 'Stop'
if ($ExePath -like '*.py') {
    if (-not $PythonPath) { $PythonPath = (Get-Command pythonw.exe).Source }
    $action = New-ScheduledTaskAction -Execute $PythonPath -Argument "`"$(Resolve-Path $ExePath)`" --elevated-runner"
} else {
    $action = New-ScheduledTaskAction -Execute $ExePath -Argument "--elevated-runner"
}
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Software Updater Elevated Helper' -Action $action `
    -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "Registered 'Software Updater Elevated Helper'. The app will queue privileged updates silently."
