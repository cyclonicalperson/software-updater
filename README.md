# Software Updater

A GUI-based software updater for Windows 10/11, built with Python and PyQt6.<br>
Designed to streamline the process of checking for, downloading, and installing updates for various applications.<br>
See [Privacy Policy](PRIVACY.md) -- no telemetry or accounts; data stays on your PC.<br>
<p align="center">
  <img src="https://github.com/user-attachments/assets/d2eafbc5-2038-4e26-97be-39d11a0c57bd">
</p>

## Requirements

- **Windows 10 (1809+) / 11** (Older versions not supported)
- **winget** (Windows Package Manager): ships normally with Windows via _App Installer_ and is used in place -- the app no longer downloads winget or a PowerShell module at first start. If winget is missing, the app says so and links to https://aka.ms/getwinget. A build may optionally bundle a winget copy: run `.\build.ps1 -Variant Bundled` (system winget is still preferred when healthy).

## Features

- **Frameless Custom UI**: Modern interface with draggable title bar and custom window controls.
- **Update Management**: Check for updates, download, and install them seamlessly.
- **Selective Updates**: Choose specific applications to update.
- **Skip Updates**: Option to skip updates for selected applications.
- **Process Control**: Ability to stop ongoing update processes.
- **Per-app progress**: While updating, a thin strip under the overall bar shows each in-flight app with its phase (downloading/installing/verifying) and elapsed time, so a slow installer never looks frozen. Toggleable in Settings.
- **Logon reminder (optional, off by default)**: Start the app hidden in the tray at Windows logon; it checks in the background and notifies only if updates are waiting. Uses a per-user startup entry — no admin needed, removed again when toggled off.

## Usage

No first-run installs and no administrator needed to start. Individual app installers may still prompt via UAC/winget themselves.<br>
Config lives in `%LOCALAPPDATA%\Software Updater\config.json` (seeded from the packaged `config.default.json`); place a writable `config.json` next to the .exe for portable mode.<br>
Clicking an already-selected app entry unselects it.<br>

### - App Lists -

The **Available Updates** list shows all apps with updates that may be installed.<br><br>
The **Skipped Updates** list shows all apps which will not be checked for updates and ignored. <br>Apps may be added to this list from any of the other two lists.<br><br>
The **Installed Apps** list shows all apps detected on the system. <br>Apps in <i>italic</i> with a red background are not supported for automatic updates.<br><br>

### - Buttons -

Apps may be updated in two ways:

- All at once with the **Update All Apps** button, or
- Only the checkmarked apps with the **Update Selected Apps** button.<br>

The **Stop Update Process** button appears when the update process starts, and will stop further app updates. <br> Currently running updates will still finish.<br><br>
The **Skip/Restore Updates for Selected App** button will appear when an app is selected, and moves the app to and from the **Skipped Updates** list.<br>

The **cogwheel button** right of the progress bar opens the app config. Settings are saved permanently and also cover verifying updates after installing, silent installs / accepting winget agreements, showing unsupported apps, and confirmations before Update All / closing mid-update. The tray, logon-reminder, and per-app progress toggles all apply immediately, no restart needed; hover the buttons in the **Data & support** section to see exactly what each one does. The divider between the app list and the log can be dragged; window size and divider position are remembered.

- The **Number of Apps Updated at Once** setting is how many update processes will run at once. <br>Running many processes may slow down the entire system (since the app will utilize up to 100% of the CPU).<br><br>

## FAQ

**- Can the application update all apps?<br>**
No, only apps present in winget (Windows Package Manager) can be updated.<br>
This does not include more uncommon apps.<br><br>

**- How does the exclusion list work?<br>**
Any app in the **Installed Apps** or **Available Updates** list can be selected and excluded by pressing the '**Skip Updates**' button.
Apps can be returned back to the installed apps list by selecting an app in the exclusion list and pressing the '**Restore Updates**' button.<br>
Any apps in the exclusion list will have their updates skipped.

## Installation (for development)

1. Clone the repository:

   ```bash
   git clone https://github.com/cyclonicalperson/software-updater.git
   cd software-updater
   ```

2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/):

   ```powershell
   winget install astral-sh.uv
   ```

3. Install the dependencies (uv also downloads the right Python and creates `.venv`), then the git hooks:

   ```powershell
   uv sync
   uv run prek install
   ```

Run the application using:

```powershell
uv run src/gui.py
```

Other useful commands:

```powershell
uv run pytest                 # tests, add --cov for coverage
uv run prek run --all-files   # every hook: lint, lockfile, workflow audit, tests
uv add <package>              # add a dependency, updates uv.lock too
uv lock --upgrade             # update everything, skips releases younger than 7 days
```

Settings (concurrency, silent install, verification, ...) are saved permanently to `%LOCALAPPDATA%\Software Updater\config.json`. Exclusions are centralized in the **same folder** (`exclusions.json`, resolved through the same `config_dir()` - including portable mode, where a writable `config.json` next to the .exe moves both files there). Window size / splitter position are remembered between runs.

## Building (two variants)

```powershell
.\build.ps1                    # Standard: one-directory build, no bundled winget, unsigned
.\build.ps1 -Variant Bundled   # Bundled: includes extracted winget payload
.\build.ps1 -OneFile -Sign     # Single-file build, code-signed (see below)
```

- **Standard** -- for normal Windows 10 (1809+) / 11 installs, which ship winget via the inbox App Installer.
- **Bundled Winget** -- additionally packages `src\bundled-winget\winget.exe` (fetched by `scripts\fetch_bundled_winget.ps1`, pinned + SHA-256-verified, ~219 MB source bundle) for LTSC / Server / Store-less systems that have no winget. The app always prefers a _working_ system winget and falls back to the bundled copy.
- Default layout is **one-directory** (faster start, fewer SmartScreen/AV heuristics than a self-extracting one-file exe); `-OneFile` produces a single portable `.exe`.

### Code signing

Unsigned builds trigger Windows SmartScreen warnings on other machines. Sign with `-Sign` plus a certificate (`SU_SIGN_THUMBPRINT`, or `SU_SIGN_PFX`/`SU_SIGN_PFX_PASSWORD`):

```powershell
$env:SU_SIGN_THUMBPRINT = "<thumbprint of your code-signing cert>"
.\build.ps1 -Variant Bundled -Sign
```

An **EV** certificate (or Microsoft Azure Trusted Signing) is trusted immediately; an **OV** cert builds reputation over downloads; a self-signed cert only helps on machines where you install it as trusted. Signing uses `signtool` from the Windows SDK with an RFC3161 timestamp, so signatures survive certificate expiry.

**Free option for open source:** [SignPath Foundation](https://signpath.org) provides free code-signing certificates for OSS projects. Apply with your project, then set the `SIGNPATH_API_TOKEN`, `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, and `SIGNPATH_POLICY_SLUG` repository secrets -- CI signs artifacts automatically and the tag release uses the signed copies. Configure only one signing method at a time.

### Releasing

1. Bump the version in `src/config.py`, `software_updater.spec` and with `uv version <X.Y.Z>` (updates `pyproject.toml` and `uv.lock`). The tests fail if they don't match.
2. Run `scripts\release.ps1` (or double-click `scripts\release.bat`) to tag and push, or start the **Release** workflow from the Actions tab.
3. Review and publish the draft release.

## One-file vs one-directory

Measured for the Standard variant, and in general:

|                       | One-file (single .exe)                                                  | One-directory (folder/zip)                             |
| --------------------- | ----------------------------------------------------------------------- | ------------------------------------------------------ |
| Size                  | **23 MB**, one file                                                     | 61 MB folder (zips to 24 MB)                           |
| Portability           | Copy one file anywhere, run                                             | Copy/extract a folder first                            |
| Startup               | Extracts payload to a temp folder on _every_ launch (slower cold start) | Starts directly from disk (faster)                     |
| Bundled winget        | Impractical -- a ~200 MB payload would re-extract every launch           | **Bundled variant ships this way**                     |
| Antivirus/SmartScreen | Self-extraction trips heuristics more often                             | Sign the main .exe; plain files, fewer false positives |
| Updating/replacing    | Replace one file                                                        | Replace the folder                                     |
| Multiple instances    | Temp-extraction locking can annoy                                       | No extraction, no locks                                |

## Diagnostics, details & data

- **Diagnostics** button copies versions/elevation/pins and the `app.log` tail to the clipboard.
- **Double-click** any app for `winget show` details plus shortcuts to the winget/app logs.
- **Ctrl+F** filters all lists; **F5** refreshes in the background.
- Settings can **export/import a config bundle** (config + exclusions) as a zip.
- Optional **elevated helper**: run `scripts\register_elevated_helper.ps1 -ExePath <exe>` once in an admin PowerShell; afterwards privileged updates queue silently via the scheduled task instead of prompting with UAC each time.
- Advanced packaging alternative: `scripts\build-msix.ps1` packages a one-directory build as a signed MSIX (declared App Installer dependency, clean updates).

## Elevation

You do **not** need to run the app as administrator normally. A few packages require it (e.g. ChatGPT's packaged-service registration). The log explains this when it happens and offers to relaunch elevated; the status line at startup also notes when you are not elevated.

## Directory Structure

```terminal
software-updater/
├── src/
│   ├── gui.py                         # Main GUI application
│   ├── frameless_window.py            # GUI component for replacing the default Windows window
│   ├── gui_functions.py               # Logic for the GUI
│   ├── gui_styles.qss                 # CSS for the GUI
│   ├── updater.py                     # Logic for automatically updating applications
│   ├── config.py                      # Persistent config in %LOCALAPPDATA% (portable-aware)
│   ├── config.default.json            # Packaged default config, copied on first run
│   ├── icon.ico                       # App icon (teal-outlined gear for dark taskbars)
│   └── settings.ico                   # Settings button icon
├── tests/                             # pytest suite (parser, updater classifier, config)
├── scripts/
│   ├── fetch_bundled_winget.ps1       # Build-time only: extracts official winget payload
│   ├── register_elevated_helper.ps1   # Optional: silent-elevation scheduled task
│   ├── build-msix.ps1                 # Package a one-dir build as MSIX
│   └── release.ps1 / release.bat      # Tag and push a release
├── packaging/
│   └── AppxManifest.xml               # MSIX manifest template
├── .github/workflows/
│   ├── ci.yml                         # Lint + build.yml on every PR, never signed
│   ├── build.yml                      # Tests + every build variant, optional signing
│   ├── release.yml                    # Signed builds + draft GitHub release
│   ├── security.yml                   # OSV vulnerability scan
│   └── scripts/                       # PowerShell used by the workflows
├── build.ps1                          # Standard/Bundled, one-dir/one-file, optional signing
├── software_updater.spec              # PyInstaller config
├── pyproject.toml                     # Dependencies and tool settings
├── uv.lock                            # Exact versions and hashes of every dependency
├── .pre-commit-config.yaml            # prek hooks
├── CHANGELOG.md
└── THIRD_PARTY_NOTICES.md
```

## Contributing

Feel free to open issues or submit pull requests for improvements or bug fixes.

## License

GPL-3.0 License. See [LICENSE](LICENSE) for details.
