@echo off
REM Double-click release helper: prompts for version + message,
REM runs tests, then tags and pushes vX.Y.Z (triggers CI release).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\release.ps1" %*
pause
