# Third-party notices

Software Updater is GPL-3.0 (see LICENSE). Bundled/used components:

- **PyQt6** (Qt 6, PySide-equivalent binding by Riverbank) — GPLv3 / commercial.
  Distributed under GPLv3 with this project; Qt and PyQt sources: https://www.riverbankcomputing.com/software/pyqt/
- **PyInstaller** — GPLv2 with PyInstaller exception (build tool only, not linked at runtime).
- **Windows Package Manager (winget-cli)** — MIT License, Microsoft. Only present in the
  optional *Bundled Winget* variant, extracted from Microsoft's official release MSIX
  bundle by `scripts/fetch_bundled_winget.ps1` (not redistributed from this repo).
- **pytest** — MIT (test tool only).

Bundled-variant users: winget-cli and its dependencies remain subject to Microsoft's
terms for the App Installer package.
