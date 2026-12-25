# Implementation Plan - update-progress-tray-reminders

<!-- Plan/act use specs/active/update-progress-tray-reminders/plan.md. After Retain: specs/completed/update-progress-tray-reminders/plan.md. -->
<!-- This plan should align with update-progress-tray-reminders_spec.md in the same folder. -->

## Summary

Ship six spec items in dependency order: (1) a time-boxed installer-progress
spike whose recorded outcome gates the progress fidelity, (2) streamed
winget output with per-app phase signals in `updater.py`, (3) a capped
per-app progress strip (single busy bar per app, phase label + elapsed
timer) under the overall bar in `gui.py`, (4) live tray toggling, (5) the logon reminder (HKCU Run key +
hidden resident tray mode) reusing `background_check_hours`, and (6) exact
tooltips on the config dialog's last segment. Every new feature gets its own
config toggle (defaults: progress on, reminder off); disabling a feature
fully undoes its effects in-session.

## Approach

- **Spike (Task 1) — DONE 2026-12-25, outcome busy-only.** Piped winget
  1.30.320 emits no progress % (plain pipe, `CREATE_NO_WINDOW`, `--verbose`;
  fzf + Git downloads) and the diag log has no periodic progress — full
  evidence in `research.md`. Consequence: no % parsing anywhere; streamed
  lines are used only for phase markers (`Downloading ...` → downloading;
  hash-verified/installer-start → installing). No installer-launch changes
  (direct msiexec/directMSI/self-download/ConPTY) under this plan — those
  return to the user per spec Decisions.
- **Stream, don't buffer (`src/updater.py`).** Replace
  `process.communicate()` in `run_winget_update_option` with concurrent
  stdout/stderr readers (`StreamReader.read(n)` chunks, decode incrementally)
  that (a) accumulate the same combined text the classifier at
  `updater.py:236-274` consumes, unchanged, and (b) emit a new signal
  `app_progress(app_id, phase)` where `phase` ∈ {"downloading",
  "installing", "unknown"} is derived from stable streamed lines per the
  spike (`Downloading ...` → downloading; `Successfully verified installer
  hash` / installer-start markers → installing). No percentage exists to
  parse (spike-proven); the single per-app bar stays indeterminate. Emissions throttled
  to phase *changes* only. If a reader task errors mid-stream, fall back
  to whatever text accumulated and let the unchanged classifier judge it.
  Timeout via `asyncio.wait_for` around the reader tasks, `process.kill()`
  on timeout, `request_stop()`/`terminate()` semantics unchanged;
  `_processes` bookkeeping unchanged. `_installed_version` keeps
  `communicate()` (short, no progress needed).
- **Per-app strip (`src/gui.py`).** New container widget in `bottom_layout`
  directly under the overall progress row (`settings_layout`, gui.py:720),
  hidden when empty. One row per in-flight app (mockup:
  `progress-strip-mockup.html`): name label, phase label
  (downloading/installing/verifying), one thin busy `QProgressBar` under
  the phase text (tinted amber while installing, teal otherwise — via
  object-name/QSS variant), and an elapsed-time label ticked by a 1 s
  `QTimer` while the strip is visible. Rows keyed by app id, created on
  first signal for that app, removed on its outcome. Max ~4 rows visible
  plus a "+N more updating…" summary row; late apps join as slots free.
  Bars use range (0, 0) (Qt busy/indeterminate) always — spike-proved no %
  exists; phase text + ticking timer are the liveness signal. Strip never
  shown when `show_app_progress` is off. No second/installer bar and no
  `show_installer_progress` toggle (user-approved simplification).
- **Live tray.** Move tray creation out of the one-shot `__main__` block
  into a callable on the window pair (e.g. `MainWindow._apply_tray()`
  owning a `QSystemTrayIcon | None`, created lazily when
  `minimize_to_tray or background_check_hours or startup_reminder-active`
  and tray is available; `hide()` + `setVisible(False)` on disable).
  `FramelessWindow.close_to_tray` becomes a live property reading the shared
  `AppConfig` instead of the `__init__` snapshot (frameless_window.py:32).
  Config dialog checkbox gets an `on_change` callback invoking `_apply_tray`
  and drops "(restart required)" from its label. `tray_notify` wiring and
  menu actions move with the icon; Quit path (`force_quit` + close + quit)
  preserved.
- **Reminder.** New config field `startup_reminder: bool = False`. Toggling
  it (config dialog, Interface group) calls register/unregister helpers
  (`winreg`, HKCU `...\CurrentVersion\Run`, value name e.g.
  `SoftwareUpdaterReminder`, command `"<exe>" --start-in-tray`), using
  `sys.executable` when frozen; in source/dev mode (`uv run src/gui.py`)
  registration is skipped with a log line (a Run entry pointing at
  `python.exe src/gui.py` would be wrong). On every normal GUI launch, if
  `startup_reminder` is on, refresh the Run entry's path (stale-path
  repair). `--start-in-tray` in `__main__` (alongside existing
  `--upgrade-one`/`--elevated-runner` CLI modes): build window + tray as
  usual but `window.hide()` instead of `show()`, run the startup refresh,
  and when it completes with updates > 0 fire `tray_notify`; balloon
  activation shows/raises the window (existing tray activation handler).
  The startup-refresh branch of `_apply_refreshed_lists` (gui.py:548)
  learns to notify in this mode only — normal launches stay quiet.
  Single-instance guard for `--start-in-tray`: a named mutex
  (`ctypes.windll.kernel32.CreateMutexW`); if already held, exit silently
  (second logon trigger must not stack hidden processes). Cadence: the
  existing `_bg_timer`/`background_check_hours` already runs in the hidden
  process; logon itself is the immediate first check.
- **Tooltips (last segment only).** `setToolTip` on all four Data & Support
  buttons with exact-effects wording, e.g. Export: "Save a zip containing
  config.json, exclusions.json, the app.log tail, and winget pins/sources,
  to a file you choose — nothing is uploaded."; Import: "Replace current
  config.json/exclusions.json with the copies inside the chosen bundle zip
  and re-apply its winget pins; other files in the zip are ignored.";
  Diagnostics: expand existing text to name clipboard contents (versions,
  elevation, pins, sources, recent settings, app.log tail — see
  `gui_functions.collect_diagnostics`); Repair: expand to say it runs
  `winget source update`, refreshes package indexes, changes no installed
  apps. Also the segment's Close button gets a one-line tooltip if trivial.
- **Config plumbing.** Add `startup_reminder` and `show_app_progress` to
  `AppConfig` (config.py) and `config.default.json`; add the two checkboxes
  to the Interface group in the settings dialog with `on_change` callbacks
  (tray-style live apply: reminder → Run-key register/unregister; progress
  toggle → strip visibility). Note `collect_diagnostics` includes a
  settings summary line (gui_functions.py:464) — extend it with the new
  fields while there (small, in-scope consistency fix).

Sequencing: 1 (spike, done) → 2 (config fields) → 3 (streaming + signals)
→ 4 (strip UI) → 5 (live tray) → 6 (reminder, depends on 5) → 7
(dialog/tooltips) → 8 (docs). Tasks 5 and 7 are independent and may interleave.

## Execution Constraints

- Stdlib + existing dependencies only (`winreg`, `asyncio`, Qt) — no new
  packages; no admin/elevation anywhere in the new code.
- Outcome classification in `updater.py` must classify identically before
  and after streaming: keep the accumulated-text classifier untouched;
  existing `test_updater.py` expectations are the contract (test fakes gain
  a streaming interface, assertions do not weaken).
- Preserve `CREATE_NO_WINDOW`, per-app timeout kill, stop-requested
  termination, and the `--id`-then-`--name` fallback logic exactly.
- A determinate installer % may only be shown if the Task 1 spike
  demonstrated it on a real install; otherwise busy/indeterminate. Any
  need to change installer launching stops work and returns to the user.
- Toggles apply live and reversibly: off = feature's registrations, icon,
  and widgets gone in-session, config persisted via existing `_config_changed`.
- Keep diffs surgical: no unrelated refactors, no QSS overhaul beyond the
  thin-bar styling the strip needs.

## Tasks

- [x] 1. Spike installer/download progress — DONE 2026-12-25: piped winget
      emits no % (3 modes, 2 packages) and diag log has no periodic
      progress; busy-with-phase-labels adopted (evidence in `research.md`).
- [x] 2. Config fields: add `startup_reminder=False` and
      `show_app_progress=True` to `AppConfig` and `config.default.json`;
      extend `collect_diagnostics` summary line; config round-trip tests pass.
- [x] 3. Stream winget output in `updater.py`: concurrent chunk readers,
      accumulated-text classifier unchanged, timeout/stop semantics
      preserved, new `app_progress(app_id, phase)` signal emitted on phase
      changes only; update `FakeProc` in tests to a streaming fake;
      classifier tests green, plus a phase-marker parsing test.
- [x] 4. Per-app progress strip in `gui.py` (merges former installer-bar
      task — single bar per app): row-per-app widget under the overall bar
      with name, phase label updating from Task 3 signals (downloading →
      installing → verifying, amber tint while installing), elapsed timer,
      ~4-row cap + "+N more" summary, hidden when idle/off; GUI test drives
      fake signals and asserts rows appear/update/vanish and cap works.
- [x] 5. Live tray toggle: lazy tray create/remove, live `close_to_tray`,
      drop "(restart required)", background checks continue while hidden;
      GUI test toggles setting in-session and asserts icon/close behavior.
- [x] 6. Reminder: Run-key register/unregister/repair helpers,
      `--start-in-tray` hidden launch with startup notification,
      single-instance mutex, skipped registration in source mode;
      unit tests for register/unregister (mocked `winreg`) and manual
      logon test via `reg query` (see Validation).
- [x] 7. Config dialog: two new checkboxes (reminder, per-app strip)
      live-wired to Tasks 4–6; tooltips on the four Data & Support buttons
      (exact-effects wording per Approach); GUI test asserts tooltips
      non-empty and key phrases present.
- [x] 8. Docs: README (reminder, progress strip, live tray), CHANGELOG entry.

## Validation Strategy

- `uv run pytest` full suite green (extended `test_updater.py` streaming
  fakes, new `test_config_and_bundle.py` fields, `test_gui.py` strip/tray/
  tooltip tests); `uv run prek run --all-files` clean.
- Manual, on this Windows machine:
  - Update 2+ apps with concurrency 2+: per-app rows animate busy with
    phase label advancing and elapsed timers ticking, rows vanish at
    completion, overall bar/log outcomes unchanged vs. pre-change behavior.
  - Toggle each new checkbox off mid-session: strip/bars/icon/Run entry
    (`reg query HKCU\...\Run`) disappear immediately; re-enable restores.
  - Launch with `--start-in-tray` (reminder on): no window, tray icon
    present, balloon only if updates exist, click opens window; second
    launch exits silently (mutex); disable reminder → Run entry gone.
  - Hover all four Data & Support buttons: tooltips match actual effects
    in `gui_functions` (bundle members, clipboard contents, source repair).
- Spike evidence in `research.md` (Task 1) — done; Task 4 follows its
  busy-only conclusion (no % parsing anywhere).
- Actual results (2026-12-25/26): `uv run pytest` 70 passed, 4 skipped;
  `uv run prek run --all-files` clean. Real-HKCU register→query→unregister
  round-trip and `--start-in-tray` resident/mutex smoke test passed.
  User's live multi-app update run exercised the strip and exposed two
  fixes (label colors, `--include-unknown` retry), both covered by tests.
  Not done: logon test with a frozen .exe build (source mode skips
  registration by design).

## Risks / Follow-ups

All risks below were resolved before implementation (2026-12-25):

- **Installer/download % feasibility — RESOLVED (spike):** no determinate %
  is obtainable from piped winget (evidence in `research.md`); busy bars
  with phase labels are the shipped design. ConPTY/direct-installer routes
  remain possible follow-ups requiring a new user decision.
- **Streaming regression:** resolved by construction — the classifier keeps
  consuming the identical accumulated text; only transport changes. The
  existing `test_updater.py` classification assertions are the contract
  (fakes gain streaming, assertions don't weaken), plus a reader-error
  fallback to accumulated text.
- **Winget output variance:** resolved by the spike — piped output is a
  fixed 6-line shape on winget 1.30.320; phase parsing keys only off the
  two stable markers (`Downloading ...`, `Successfully verified installer
  hash`), emits on change only, and degrades to "unknown/busy" on anything
  unexpected. No `%`/`\r` parsing exists to break.
- **Tray balloon lifetime:** resolved by the hidden-resident-tray-mode
  decision — the icon (and balloon) lives as long as the opted-in process;
  click opens the window, tray Quit dismisses. No exit-after-notify path.
- **Run-key hygiene:** resolved — frozen-exe path only (skipped + logged in
  source mode), path re-registered/repaired on every enabled launch,
  removed on toggle-off; manual validation via `reg query`. AV-heuristic
  risk on Run writes accepted (user-chosen mechanism, HKCU/no-admin).
- **Resident hidden process surprise:** mitigated in-plan — tray tooltip
  reads "Software Updater (running in background)" in reminder mode and
  the config checkbox label states the app stays in the tray after logon.
- **Single-instance stacking:** resolved — named mutex, second
  `--start-in-tray` instance exits silently.
