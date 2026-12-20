# Privacy Policy

Software Updater collects no telemetry, analytics, accounts, or advertising data.

## Local data

Stored only on your PC, in `%LOCALAPPDATA%\Software Updater\` (or next to the
executable in portable mode):

- `config.json` — settings, per-app outcome history, window/UI state
- `exclusions.json` — apps you chose to skip
- `app.log` — local diagnostic log (versions, outcomes, errors)
- `elevated-queue.json` / `elevated-result.log` — only if you use the optional
  elevated helper task; deleted after the queued updates run

Nothing in these files is sent anywhere unless you explicitly export a
config bundle or copy diagnostics yourself.

## Network activity

- **App updates:** winget downloads packages from its configured sources
  (Microsoft Store / winget community repository). Those downloads are
  handled by winget and are subject to Microsoft's and each publisher's
  terms, including any diagnostics winget itself sends to Microsoft under
  its own settings.
- **Update check (optional, on by default):** one HTTPS request to the
  GitHub API (`api.github.com`) on startup, sending only a standard
  User-Agent string. Disable it in Settings → "Check for Software Updater
  updates on startup". GitHub sees your IP address as part of any HTTPS
  request, as any server does.
- No other network communication takes place. There are no embedded
  trackers, analytics, or developer-operated servers.

## Removal

Deleting the program folder removes the app. Deleting the data folder
above additionally removes all settings, exclusions, pins history, and logs.
Winget pins you created through the app remain in winget until removed
with `winget pin remove`.
