# update-progress-tray-reminders - Intent and Specifications

## Summary

Make long updates visibly alive per app, remind the user that updates are
waiting without them having to open the app first, and make the tray and
config explanations behave as users expect. Six related items:

1. A K-Lite-style reminder that updates are available.
2. Small per-app progress bars during an update run.
3. Hover tooltips explaining the buttons in the last config segment.
4. Best-effort installer progress (at least standard MSI) — resolved by
   spike to phase-labeled busy indication on the per-app bar (see Scope).
5. Minimize-to-tray taking effect without an app restart.
6. Hover tooltips for the four Data & Support items.

## Problem

- **Silent-seeming updates:** Today there is one overall progress bar, and it
  only advances when an app finishes (`UpdateManager` emits progress on
  completion; `winget upgrade` output is buffered with `communicate()`).
  A slow download/install looks frozen.
- **No proactive reminder:** The app only surfaces "updates available" while
  it is already running (background timer + tray notification). If the user
  never opens it, nothing reminds them — unlike K-Lite Codec Pack, whose
  `klcp_update` checker runs at startup and pops a notification when a new
  version exists.
- **Tray setting needs a restart:** The tray icon is created once at launch,
  only when `minimize_to_tray` or background checks were already on, and
  `FramelessWindow.close_to_tray` is snapshotted in `__init__`. Toggling the
  setting mid-session does nothing until restart (the label admits this).
- **Unexplained config buttons:** In the config dialog's last segment
  (Data & support), Export/Import have no tooltip at all and the other two
  are only terse; the user cannot tell what each button does or what its
  side effects are without trying it.

## Scope

- **Reminder (logon check + notify):** When Windows starts/logs on (and per
  the existing periodic background-check cadence while applicable), the app
  checks for updates in the background without showing its window. If
  updates are available it shows a notification; activating it opens the app
  to the updates. If none are available, it stays silent. Registration is
  via an HKCU Run key (user decision); cadence reuses the existing
  `background_check_hours` setting; the reminder is off by default and
  opting in registers the Run entry.
- **Per-app progress (single bar per app, phase-labeled):** During an
  update run, each app currently being updated shows one small/thin
  indeterminate progress indicator in a strip under the overall bar, so the
  user can see that specific app is progressing (not frozen). Each row
  shows the app name, the current phase ("downloading" / "installing" /
  "verifying"), the busy bar (tinted differently while installing), and an
  elapsed timer for that app — the ticking timer is the honest liveness /
  stuck signal. Strip capped at ~4 visible rows plus a "+N more updating…"
  summary; hidden when idle. Parallel installs (`concurrent_updates` > 1)
  each get a row; the existing overall bar remains.
- **Installer progress (best-effort):** Attempt to fetch real installation
  progress from the underlying installer — at minimum for standardized MSI
  packages. Resolved by the 2026-12-25 spike (`research.md`): piped winget
  emits no progress in any tested mode, so no determinate % exists to show;
  the "installing" phase label + tint on the per-app bar is the shipped
  form of this item. No fake percentages. (Determinate installer progress
  via PTY or replacing winget's install path remains a possible follow-up
  requiring a fresh decision.)
- **Config tooltips:** Every button in the config dialog's last segment
  explains, on hover, exactly what it does (including side effects/effects
  on files). This includes the four Data & Support items: Export config
  bundle, Import config bundle, Copy diagnostics, Repair winget sources
  (expanding the two tooltips that already exist).
- **Tray without restart:** Toggling "Minimize to system tray" in config
  takes effect immediately: enabling creates the tray icon and makes
  closing the window hide to the tray (process and background checks keep
  running; Quit is via the tray menu) in the same session; disabling
  removes the icon and makes close quit again. No restart-required label.
- **Data & Support tooltips:** Covered by the config-tooltips item above
  (called out separately because the user explicitly wants to understand
  all four items; wording should say what happens to the user's data —
  e.g. what the bundle contains, what copying diagnostics puts on the
  clipboard, what repairing sources changes).

## Out of Scope

- Replacing winget as the install engine, or downloading/running installers
  directly — except the minimal changes the Plan phase may propose solely
  to obtain installer progress, if research proves that necessary (a
  decision, not an assumption).
- New scheduling UI beyond what the reminder needs; no accounts, telemetry,
  or network calls beyond existing winget/source checks.
- Self-updating of Software Updater itself beyond the existing
  `check_for_app_updates` behavior.
- Progress fidelity guarantees for non-MSI installer technologies
  (NSIS/Inno/etc.) beyond the busy fallback.

## Constraints

- Every new feature in this change is config-togglable, with a separate
  toggle per feature (user requirement): reminder on/off, per-app progress
  strip on/off. The tray feature reuses its
  existing toggle, now effective live. Tooltips are exempt — always on.
  Progress-bar toggles default to on; the reminder defaults to off.
- No admin rights required to register/unregister the reminder (HKCU Run
  key, no elevation); portable mode must not break (no crash, no stray
  entries pointing at a moved .exe — Plan to decide exact behavior).
- Disabling a feature must fully undo its effects (Run entry removed,
  tray icon removed, bars hidden), not merely hide its UI.

## Success Criteria

- With reminders enabled, logon (or the configured cadence) produces a
  background check and, only if updates exist, a notification that opens
  the app; with reminders disabled or none available, nothing appears.
- During any update run, each in-flight app shows a live per-app indicator
  (never a frozen-looking bar) in the capped strip under the overall bar,
  with phase label advancing downloading → installing → verifying and an
  elapsed timer ticking; no fake percentages anywhere.
- Toggling tray, reminder, or either progress feature in config takes
  effect in the current session with no restart and no leftover
  registration/icon/UI.
- Hovering every button in the config dialog's last segment explains
  exactly what it does, including data effects for the four Data &
  Support items.

## Decisions

- Reminder: HKCU Run key at logon + background check reusing
  `background_check_hours`; off by default; opt-in registers the entry,
  opt-out removes it. The Run entry launches the app in a hidden resident
  tray mode (window hidden, tray icon present, background timer running);
  the notification is the tray balloon, whose activation opens the window.
- Progress strip: single toggle (`show_app_progress`, default on);
  labelled strip under the overall bar, ~4 rows visible max plus "+N more"
  summary, hidden when idle. One busy bar per app with phase label, tint
  change while installing, and elapsed timer (mockup:
  `progress-strip-mockup.html`, approved by user 2026-12-25).
- Installer progress fidelity: best-effort determinate % with mandatory
  busy fallback. The Plan-phase spike succeeding *or* proving busy-only
  is equally acceptable; changing how installers are launched (direct
  msiexec, directMSI, self-downloaded installers) requires returning to
  the user before planning on it.
- **Spike outcome (2026-12-25, winget 1.30.320 — see `research.md`):**
  piped winget emits no progress % in any tested mode (plain pipe,
  `CREATE_NO_WINDOW`, `--verbose`; fzf + Git downloads), and the winget
  diag log carries no periodic progress. Determinate % is therefore not
  reliably obtainable without a PTY or replacing winget's install path.
  Resolved: a single busy/indeterminate bar per app, differentiated by
  phase label ("downloading" → "installing" → "verifying") derived from
  streamed winget lines, with elapsed timer; no second bar.
- Tray: create/remove the tray icon live with the toggle; close hides to
  tray while enabled; background checks continue while hidden.
- Tooltips: last config segment only (not every control); the four Data &
  Support tooltips explicitly state data/clipboard/filesystem effects.
  Exact wording is finalized in Plan.
- Post-implementation fixes (2026-12-25 manual test): strip labels need
  explicit QSS colors (Qt does not cascade `color` to `QLabel` text);
  apps whose installed version winget cannot determine (e.g. OpenAL) are
  retried once with `--include-unknown`.

## Open Questions

None blocking. Resolved before implementation (2026-12-25):

- **Installer-progress feasibility:** spike-proven busy-only (see Decisions
  and `research.md`); a follow-up requiring ConPTY or installer-launch
  changes would need a fresh user decision.
- **Reminder edge cases:** stale Run path repaired on each enabled launch;
  duplicate instances suppressed by a named mutex; source/dev mode skips
  registration (frozen .exe only). Details in `plan.md`.
