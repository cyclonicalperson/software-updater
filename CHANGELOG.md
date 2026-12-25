# Changelog

## [Unreleased]
- Per-app progress strip: one busy bar per in-flight app (phase: downloading →
  installing → verifying, elapsed timer, max 4 rows + "+N more") under the
  overall progress bar, driven by streamed winget output. Toggleable
  (`show_app_progress`, default on).
- Optional logon reminder (`startup_reminder`, default off): a per-user Run
  entry starts the app hidden in the tray at Windows logon and notifies only
  when updates are available; cadence reuses the background-check setting.
- Minimize-to-tray now applies live (tray icon created/removed in-session);
  no restart required.
- Exact-effect tooltips on all Data & support buttons in Settings.

## [2.1.1]
- Build/CI maintenance: faster, smaller PyInstaller builds (unused Qt modules excluded), MSIX icons generated with PyQt6 (Pillow dropped).
- Project migrated to `pyproject.toml` + `uv.lock` with `prek` hooks (lint, lockfile, workflow, tests); app code moved under `src/`.
- CI hardening: actions pinned to commit hashes, Dependabot weekly updates with cooldown, OSV security scanning.
- Dependabot bumps: actions/checkout 7, actions/setup-python 7, SignPath action 3.3.

## [2.1.0]
- Per-app update timeouts with process termination; restart-required (3010/1641) detection.
- Winget output pinned to en-US (winget ≥1.30) for locale-independent parsing.
- Window appears immediately; app lists load asynchronously.
- App-list filter (Ctrl+F), remembered checkbox state, double-click app details
  (winget show + log shortcuts), Diagnostics button, config export/import bundles.
- Optional tray icon + background refresh timer; startup self-update check.
- Optional sequential (one-at-a-time) updates; elevated scheduled-task helper for
  silent privileged updates.
- MSIX packaging scaffolding (`scripts/build-msix.ps1`).
- CI: tests, Azure Trusted Signing hook, draft GitHub Releases on tags.
- Window geometry/splitter/tab centralized in config.json (migrated from registry).
- Permanent config (`%LOCALAPPDATA%\Software Updater\config.json`) with portable mode.
- Verified-after-update reporting; distinct failure classification
  (no-applicable-upgrade, needs-administrator, cancelled).
- Resizable splitter + frameless edge/corner resizing, remembered UI state.
- Two build variants (Standard / Bundled Winget), one-dir/one-file layouts,
  optional code signing in `build.ps1`.
- Click selected app entry again to unselect; outlined gear icon.
- No first-run downloads: no auto-install of winget or the WinGet PowerShell module.
- Immediate per-app verification with user-scope retry for staged installs;
  delayed 90s re-check and winget pinning for still-unverified packages.
- Pin management in the UI (pinned apps visible, pin/unpin from details/context menu),
  per-app status icons, winget source repair, 60s winget result caching.
- Pre-flight elevation warning from outcome history; elevated scheduled-task helper.

## [2.0.2]
- Winget-based GUI updater with frameless window, skip list, concurrent updates.
