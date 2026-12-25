"""Persistent app configuration, stored next to exclusions.json.

Default location is %LOCALAPPDATA%\\Software Updater\\config.json so it
survives restarts and PyInstaller rebuilds. A writable config.json
shipped next to the .exe selects portable mode (that folder is used
instead); $SOFTWARE_UPDATER_CONFIG_DIR overrides both. A bundled
config.default.json is copied to the target on first run. A config
*inside* the one-file .exe itself is not possible -- PyInstaller
extracts it to a temp folder wiped on exit -- hence the copy-out.
Window geometry / splitter / last-tab UI state also live here
(base64-encoded Qt state in ui_* fields) so everything user-related
is centralized in this one file next to exclusions.json.
"""

APP_VERSION = "2.1.1"  # keep in sync with software_updater.spec
import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field


def config_dir() -> str:
    if os.getenv("SOFTWARE_UPDATER_CONFIG_DIR"):
        return os.getenv("SOFTWARE_UPDATER_CONFIG_DIR")
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        # Portable mode: user placed a config.json next to the .exe.
        if os.path.isfile(os.path.join(exe_dir, "config.json")) and os.access(exe_dir, os.W_OK):
            return exe_dir
    base = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Software Updater")


CONFIG_FILE = os.path.join(config_dir(), "config.json")


@dataclass
class AppConfig:
    concurrent_updates: int = 2
    # Re-query winget after updating and report apps still listed as
    # updatable instead of silently claiming success.
    verify_after_update: bool = True
    silent_install: bool = True
    # Pass --accept-source-agreements / --accept-package-agreements.
    accept_agreements: bool = True
    # Show not-supported-for-updates rows (italic/red) in Installed Apps.
    show_unsupported: bool = True
    confirm_before_update_all: bool = False
    confirm_close_while_updating: bool = True
    # Only warn once that >5 concurrent updates can saturate the system.
    warned_high_concurrency: bool = False
    # Run installs strictly one at a time (avoids stacked UAC prompts
    # from concurrent elevated installers; slower).
    sequential_updates: bool = False
    # After a reported-success install whose version winget still shows
    # as old, retry once with --scope user (per-user vs machine installs).
    retry_other_scope: bool = True
    check_for_app_updates: bool = True
    minimize_to_tray: bool = False
    # Logon reminder: HKCU Run entry launches --start-in-tray at logon;
    # cadence still comes from background_check_hours. Off by default.
    startup_reminder: bool = False
    # Per-app progress strip under the overall bar (busy bars + phase).
    show_app_progress: bool = True
    background_check_hours: int = 0  # 0 = off
    update_timeout_minutes: int = 30  # per app; 0 = no timeout
    ui_font_size: int = 10
    high_contrast: bool = False
    # UI state formerly in QSettings/registry, centralized here.
    ui_window_geometry: str = ""  # base64 Qt saveGeometry()
    ui_splitter_state: str = ""  # base64 QSplitter.saveState()
    last_tab: int = 0
    # Per-app last outcome history (id -> {outcome, ts}); drives the
    # pre-flight elevation warning for apps that needed admin before.
    app_history: dict = field(default_factory=dict)

    def __post_init__(self):
        self.concurrent_updates = max(1, min(10, int(self.concurrent_updates)))


def _bundled_default_config() -> str | None:
    if getattr(sys, "frozen", False):
        cand = os.path.join(sys._MEIPASS, "config.default.json")
    else:
        cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.default.json")
    return cand if os.path.isfile(cand) else None


def load_config(path: str = CONFIG_FILE) -> AppConfig:
    if not os.path.isfile(path):
        # First run: seed from the config packaged with the app.
        if (template := _bundled_default_config()) and os.path.abspath(template) != os.path.abspath(path):
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.copyfile(template, path)
            except OSError:
                pass  # read-only location: fall back to in-memory defaults below
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        known = {k: v for k, v in data.items() if k in AppConfig.__dataclass_fields__}
        return AppConfig(**known)
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
        return AppConfig()


def save_config(config: AppConfig, path: str = CONFIG_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(asdict(config), f, indent=4)
    os.replace(tmp, path)  # atomic: a crash mid-write can't corrupt config
