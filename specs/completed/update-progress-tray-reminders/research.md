# Research notes — update-progress-tray-reminders

Preliminary, code-verified findings to seed the Plan-phase feasibility spike.
Nothing here is a design decision yet.

## Current state (verified in code)

- `src/updater.py`: `UpdateManager` runs `winget upgrade ... --silent
  --accept-*-agreements --disable-interactivity` via
  `asyncio.create_subprocess_exec(..., stdout=PIPE, stderr=PIPE)` and
  `await process.communicate()`. Output is fully buffered and only parsed
  after exit; `update_progress` fires once per completed app
  (completed/total). There is no streaming reader, so no live download or
  install output reaches the GUI today.
- `src/gui.py`: one overall `QProgressBar`; `update_status()` sets it and
  logs per-app outcomes. `update_app_being_processed(str)` signal exists
  but carries only the app name, no phase/percentage.
- Concurrency: `asyncio.Semaphore(concurrent_limit)` (config
  `concurrent_updates`, default 2, max 10) — up to N winget processes run
  in parallel, so per-install bars must be keyed per app/process.

## Installer progress — candidate avenues (unverified, spike targets)

1. **Stream winget stdout line-by-line** (readline/`\r`-split instead of
   `communicate()`): winget prints download progress in interactive runs;
   whether a determinate % (vs. spinner frames) survives piping +
   `--disable-interactivity`/`--silent` is unknown. Cheapest to test;
   also improves log liveness even if % parsing fails.
2. **Winget diagnostic log** (`%LOCALAPPDATA%\Packages\Microsoft.DesktopAppInstaller_*\
   LocalState\DiagOutputDir`): winget logs installer execution in detail;
   may contain per-installer start/end and possibly MSI action lines.
   Log tailing is fragile (flush timing, format varies by version).
3. **MSI-specific:** Windows Installer does not expose a plain "percent"
   file or stdout stream to a parent process; progress is an internal
   callback between msiexec and the (hidden, because silent) UI. Standard
   workarounds: (a) run `msiexec` ourselves with verbose logging
   (`/L*v`) and infer progress from logged action sequence — but the total
   action count is unknown ahead of time, so this yields at best a
   monotonic busy indicator, not a true %; (b) winget's experimental
   `directMSI` setting (installs MSIs via MSI APIs instead of msiexec) —
   may surface progress differently, but changes install semantics and
   would need its own validation.
4. **Download-yourself path:** `winget download` then run the installer
   directly — gives full control (download % is determinate) but replaces
   winget's install orchestration (agreements, scope retry, verification
   logic in `updater.py`) and is the highest-risk option. Out of scope
   unless the spike proves avenues 1–3 insufficient *and* the user accepts
   that trade-off.

Expected outcome (hypothesis, to confirm): download phase determinate via
(1); MSI install phase busy-indeterminate via (2)/(3a) activity signals;
non-trivial true MSI % unlikely without (3b) or (4). The spec's
busy-fallback requirement exists precisely so this hypothesis, if
confirmed, is still shippable.

## Spike results (2026-12-25, winget 1.30.320, this machine)

Method: `winget download` (no installs performed) for `junegunn.fzf`
(2.4 MB, MSI/wix) and `Git.Git` (~70 MB, inno), stdout piped, raw
`os.read` chunk timing; modes: plain pipe and `CREATE_NO_WINDOW` (the
app's launch mode), plus `--verbose` on fzf. Also inspected the newest
DiagOutputDir log.

Findings:

- **Piped winget emits no progress in any mode tested.** Output was
  exactly 6 lines (LF-terminated): `Found ...`, license lines,
  `Downloading <url>`, `Successfully verified installer hash`,
  `Installer downloaded: ...`. Zero `%`/size-progress fragments, even
  for the ~70 MB Git download (~3 s). `--verbose` changed nothing on
  stdout. Winget evidently only renders its progress bar to a real
  console (TTY), which the app deliberately does not allocate
  (`CREATE_NO_WINDOW` + pipes).
- **Winget diag log has no periodic progress either** — only
  "Downloading to path ..." and "Download completed." events.
- Therefore avenues (1) streamed-% and (2) log-% are **closed** for
  determinate download progress; (3) MSI install % remains without a
  channel under winget-driven silent installs. The only remaining
  determinate routes are a ConPTY/PTY spawn (parse terminal redraws —
  heavy, fragile across winget versions) or replacing winget's install
  path (avenue 4) — both excluded by spec Decisions unless the user
  reopens them.

**Resolved conclusion:** bars are busy/indeterminate, differentiated by
phase derived from stable streamed lines (`Downloading ...` →
"downloading"; installer-start/hash-verified markers → "installing").
This satisfies the requirement that updates visibly not freeze, and is
the spike outcome the spec pre-accepted. (Design simplified 2026-12-25
to one bar per app with phase label + elapsed timer; mockup in
`progress-strip-mockup.html`.)

## Reminder (K-Lite analogue)

K-Lite's `klcp_update.exe` is a startup checker that periodically checks
for a new version and pops a time-limited notification linking to the
download page. Software Updater already has the pieces except the trigger:
`background_check_hours` timer + `tray_notify(...)` fire only while the app
runs, and the tray icon exists only if tray/background was enabled at
launch (`src/gui.py` `__main__`). Left open: registration mechanism
(Run key / Startup folder / Task Scheduler), portable-mode behavior, and
deduplication with the in-session timer.

## Tray without restart

Two launch-time snapshots block live toggling: the tray icon is created
once in `__main__` if enabled, and `FramelessWindow.close_to_tray` is read
once in `__init__` (`src/frameless_window.py:32`). Both already have the
hide-instead-of-quit mechanics (`closeEvent` ignores + hides); making the
setting live means re-reading config (or pushing updates) on toggle and
lazily creating the tray icon when first needed. No architectural blocker
found.
