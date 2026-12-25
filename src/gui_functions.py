import json
import os
import re
import shutil
import subprocess
import sys
import time
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import QMessageBox

from config import config_dir

# Exclusions live centrally next to config.json in config_dir()
# (%LOCALAPPDATA%\Software Updater by default, the .exe folder in
# portable mode). Resolved dynamically so all three always agree.
def exclusions_path() -> str:
    return os.path.join(config_dir(), "exclusions.json")


def darken_titlebar(widget) -> None:
    """Ask DWM for a dark native title bar (Win10 1903+/Win11).

    Frameless main window doesn't need it, but every native dialog
    (settings, details, message boxes) otherwise gets a white title
    bar that clashes with the dark app. No-op off-Windows/on failure.
    """
    try:
        import ctypes
        hwnd = int(widget.winId())
        val = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (20 new, 19 pre-20H1)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd), ctypes.c_int(attr),
                    ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def question(parent, title, text,
             buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No):
    """QMessageBox.question with dark title bar + app icon applied."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(buttons)
    box.setWindowIcon(QIcon(resource_path("icon.ico")))
    darken_titlebar(box)
    return QMessageBox.StandardButton(box.exec())


def show_error(message: str):
    """Display a critical error dialog and exit."""
    msg_box = QMessageBox()
    msg_box.setIcon(QMessageBox.Icon.Critical)
    msg_box.setWindowTitle("Error")
    msg_box.setText(message)
    msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)
    msg_box.setWindowIcon(QIcon(resource_path("icon.ico")))
    darken_titlebar(msg_box)
    msg_box.exec()
    sys.exit()


def show_warning(message: str):
    """Display a warning dialog."""
    msg_box = QMessageBox()
    msg_box.setIcon(QMessageBox.Icon.Warning)
    msg_box.setWindowTitle("Warning")
    msg_box.setText(message)
    msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)
    msg_box.setWindowIcon(QIcon(resource_path("icon.ico")))
    darken_titlebar(msg_box)
    msg_box.exec()


_WINGET_CACHE = None

# Short-lived caching for winget queries (each call takes seconds).
# Invalidated after updates, pin changes, or on manual force-refresh.
CACHE_TTL_SECONDS = 60
_RESULT_CACHE: dict = {}


def _cache_get(key):
    entry = _RESULT_CACHE.get(key)
    if entry and time.monotonic() - entry[0] < CACHE_TTL_SECONDS:
        return [dict(x) for x in entry[1]]
    return None


def _cache_put(key, data):
    _RESULT_CACHE[key] = (time.monotonic(), [dict(x) for x in data])
    return data


def invalidate_caches():
    global _PINNED_CACHE
    _RESULT_CACHE.clear()
    _PINNED_CACHE = None


def find_winget():
    """Locate a working winget executable, or None.

    Order: $SOFTWARE_UPDATER_WINGET, PATH, the per-user WindowsApps
    alias, then bundled-winget/winget.exe shipped with the app (see
    scripts/fetch_bundled_winget.ps1) as a last resort - the system
    copy is kept current by Windows, the bundled one is pinned.
    Every candidate must answer --version. Nothing is installed automatically -
    winget ships with Windows 10 1809+/11 via App Installer, and the
    previous build downloaded a 219 MB MSIX plus an admin PowerShell
    module at first start.
    """
    global _WINGET_CACHE
    if _WINGET_CACHE is not None:
        return _WINGET_CACHE or None
    candidates = []
    if os.getenv("SOFTWARE_UPDATER_WINGET"):
        candidates.append(os.getenv("SOFTWARE_UPDATER_WINGET"))
    if which := shutil.which("winget"):
        candidates.append(which)
    local = os.getenv("LOCALAPPDATA")
    if local:
        candidates.append(os.path.join(local, "Microsoft", "WindowsApps", "winget.exe"))
    candidates.append(resource_path(os.path.join("bundled-winget", "winget.exe")))
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(os.path.dirname(sys.executable),
                                       "bundled-winget", "winget.exe"))

    for cand in candidates:
        if not cand or not os.path.isfile(cand):
            continue
        try:
            r = subprocess.run([cand, "--version"], capture_output=True, timeout=20,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode == 0:
                _WINGET_CACHE = cand
                global _WINGET_VERSION
                _WINGET_VERSION = _parse_version(r.stdout.decode("utf-8", "replace"))
                return cand
        except (OSError, subprocess.SubprocessError):
            continue
    _WINGET_CACHE = ""
    return None


_WINGET_VERSION: tuple | None = None


def _parse_version(text: str) -> tuple | None:
    m = re.search(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def winget_supports_output_locale() -> bool:
    """--output-locale arrived in winget 1.30; older builds reject it."""
    find_winget()
    return bool(_WINGET_VERSION and _WINGET_VERSION[:2] >= (1, 30))


def winget_cmd(*args) -> list[str]:
    """Argv for a winget call, pinning English output when supported so
    table parsing is locale-independent."""
    cmd = [find_winget() or "winget", *args]
    if winget_supports_output_locale():
        cmd += ["--output-locale", "en-US"]
    return cmd


def require_winget() -> str:
    """Return the winget path, or explain how to get it and exit (no auto-install)."""
    if exe := find_winget():
        return exe
    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("Winget not found")
    box.setText(
        "Windows Package Manager (winget) was not found on this PC.\n\n"
        "It normally ships with Windows 10 (1809+) / 11 as part of\n"
        "Microsoft's App Installer. Install or update App Installer from\n"
        "the Microsoft Store (or https://aka.ms/getwinget), then restart\n"
        "Software Updater.\n\n"
        "This app no longer downloads or installs winget (or any\n"
        "PowerShell module) automatically.")
    open_btn = box.addButton("Open download page", QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if box.clickedButton() is open_btn:
        QDesktopServices.openUrl(QUrl("https://aka.ms/getwinget"))
    sys.exit(1)


def load_exclusions() -> list[dict]:
    """Load exclusions from <config_dir>/exclusions.json, migrating a
    legacy copy (next to the .exe / in the working folder) on first run."""
    path = exclusions_path()
    if not os.path.isfile(path):
        legacy = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "exclusions.json")]
        if getattr(sys, "frozen", False):
            legacy.append(os.path.join(os.path.dirname(sys.executable), "exclusions.json"))
        for cand in legacy:
            if os.path.abspath(cand) != os.path.abspath(path) and os.path.isfile(cand):
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    shutil.copyfile(cand, path)
                except OSError:
                    pass
                break
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_exclusions(exclusions: list[dict]):
    """Save exclusions next to config.json (creating the dir if needed)."""
    path = exclusions_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(exclusions, f, indent=4)
    os.replace(tmp, path)


def is_elevated() -> bool:
    """True if this process has an administrator token (UAC-elevated)."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


ELEVATED_TASK_NAME = "Software Updater Elevated Helper"
ELEVATED_QUEUE = "elevated-queue.json"


def elevated_task_available() -> bool:
    """True if the optional highest-privileges scheduled task exists."""
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", ELEVATED_TASK_NAME],
                           capture_output=True, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def queue_elevated_upgrades(app_ids: list[str]) -> bool:
    """Queue ids for the elevated helper task and trigger it (no UAC prompt)."""
    try:
        path = os.path.join(config_dir(), ELEVATED_QUEUE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(app_ids, f)
        r = subprocess.run(["schtasks", "/Run", "/TN", ELEVATED_TASK_NAME],
                           capture_output=True, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def relaunch_as_admin() -> bool:
    """Relaunch this app elevated via UAC; True if the shell accepted it."""
    try:
        import ctypes
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, ""
        else:
            exe = sys.executable
            params = subprocess.list2cmdline([os.path.abspath(sys.argv[0]), *sys.argv[1:]])
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, params, os.path.dirname(exe) or None, 1)  # SW_SHOWNORMAL
        return int(rc) > 32
    except Exception:
        return False


def _winget_table_rows(output: str) -> list[list[str]]:
    """Parse a winget table (Name/Id/Version[/Available[/Source]]).

    Finds the header + dashed separator instead of assuming a fixed
    line offset, drops trailing summary lines winget appends
    (e.g. "3 upgrades available."), and slices columns by the header's
    fixed offsets - splitting on 2+ spaces breaks when a long Id
    leaves only a single space before the Version column.
    """
    lines = output.splitlines()
    start = None
    columns = []
    for i, line in enumerate(lines):
        if line.strip().startswith("Name") and i + 1 < len(lines) and set(lines[i + 1].strip()) <= {"-"}:
            start = i + 2
            columns = [line.find(w) for w in ("Name", "Id", "Version", "Available", "Source")]
            columns = [c for c in columns if c >= 0]
            break
    if start is None or len(columns) < 3:
        return []
    rows = []
    for line in lines[start:]:
        line = line.rstrip().replace("â€¦", " ").replace("…", " ").replace("\r", "")
        stripped = line.strip()
        if not stripped or stripped.endswith("available.") \
                or "have version numbers" in line or "have pins" in line \
                or "prevent upgrade" in line or "Use --include-unknown" in line \
                or re.match(r"^\d+ package\(s\) have", stripped) \
                or stripped.startswith("No newer") or stripped.startswith("No available"):
            continue
        parts = [(line[c:(columns[j + 1] if j + 1 < len(columns) else None)] or "").strip()
                 for j, c in enumerate(columns)]
        while parts and parts[-1] == "":
            parts.pop()  # trailing optional columns only
        if len(parts) >= 2:
            rows.append(parts)
    return rows


_PINNED_CACHE: set[str] | None = None


def _parse_pinned_ids(output: str) -> set[str]:
    """Extract ids from `winget pin list` output (layout varies)."""
    if not output or "no pins configured" in output.lower():
        return set()
    pinned = set()
    for line in output.splitlines():
        for tok in line.split():
            if "." in tok and re.match(r"^[\w.\-+]+$", tok) and any(c.isalpha() for c in tok):
                pinned.add(tok)
    return pinned


def get_pinned_ids() -> set[str]:
    """Ids pinned in winget itself (`winget pin list`), cached per run."""
    global _PINNED_CACHE
    if _PINNED_CACHE is not None:
        return _PINNED_CACHE
    pinned: set[str] = set()
    try:
        r = subprocess.run(winget_cmd("pin", "list", "--accept-source-agreements"),
                           capture_output=True, text=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        pinned = _parse_pinned_ids(r.stdout)
    except (subprocess.SubprocessError, OSError):
        pass
    _PINNED_CACHE = pinned
    return pinned


def show_package(app_id: str) -> str:
    """`winget show` text for an id (details dialog), best-effort."""
    try:
        r = subprocess.run(winget_cmd("show", "--id", app_id, "-e",
                                      "--accept-source-agreements", "--disable-interactivity"),
                           capture_output=True, text=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return (r.stdout or r.stderr or "").strip()
    except (subprocess.SubprocessError, OSError) as e:
        return f"Could not load details: {e}"


def winget_sources() -> str:
    """`winget source list` output (health/diagnostics), best-effort."""
    try:
        # NOTE: source subcommands reject --accept-source-agreements.
        r = subprocess.run(winget_cmd("source", "list"),
                           capture_output=True, text=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return (r.stdout or r.stderr or "").strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def repair_sources() -> tuple[int, str]:
    """`winget source update` - refreshes source indexes. (rc, output tail)"""
    try:
        r = subprocess.run(winget_cmd("source", "update", "--disable-interactivity"),
                           capture_output=True, text=True, timeout=300,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return r.returncode, out[-500:]
    except (subprocess.SubprocessError, OSError) as e:
        return -1, str(e)


_OFFICE_CHANNELS = {
    "492350f6-3a01-4f97-b9c0-c7c6ddf67d60": "Monthly Enterprise Channel",
}


def _format_office_guidance(version_to_report="", client_version="", channel_guid="") -> str:
    channel = _OFFICE_CHANNELS.get((channel_guid or "").lower(), "")
    bits = []
    if version_to_report:
        bits.append(f"installed build {version_to_report}")
    if client_version:
        bits.append(f"Click-to-Run client {client_version}")
    if channel:
        bits.append(channel)
    detail = f" ({', '.join(bits)})" if bits else ""
    return (f"Office is Click-to-Run{detail}: winget's target build may not be on your "
            f"Office update channel, in which case Office itself decides if/when it applies.")


def office_channel_info() -> str:
    """Tailored guidance string from the Click-to-Run registry, or ''."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Office\ClickToRun\Configuration") as key:
            def val(name):
                try:
                    return winreg.QueryValueEx(key, name)[0] or ""
                except OSError:
                    return ""
            return _format_office_guidance(val("VersionToReport"),
                                            val("ClientVersionToReport"),
                                            val("UpdateChannel"))
    except Exception:
        return ""


def _parse_tasklist_running(output: str, image_name: str) -> bool:
    return image_name.lower() in (output or "").lower()


def onedrive_running() -> bool:
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OneDrive.exe"],
                           capture_output=True, text=True, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return _parse_tasklist_running(r.stdout, "OneDrive.exe")
    except (subprocess.SubprocessError, OSError):
        return False


def winget_log_dir() -> str:
    local = os.getenv("LOCALAPPDATA", "")
    return os.path.join(local, "Packages",
                        "Microsoft.DesktopAppInstaller_8wekyb3d8bbwe",
                        "LocalState", "DiagOutputDir")


def collect_diagnostics(cfg=None) -> str:
    """Clipboard-ready diagnostics: versions, elevation, app.log tail, pins."""
    import platform
    lines = [
        f"Software Updater diagnostics {__import__('datetime').datetime.now():%Y-%m-%d %H:%M:%S}",
        f"OS: {platform.platform()}",
        f"Python: {sys.version.split()[0]} (frozen={getattr(sys,'frozen',False)})",
        f"Elevated: {is_elevated()}",
        f"winget: {find_winget()} version={_WINGET_VERSION}",
        f"config dir: {config_dir()}",
        f"pinned ids: {sorted(get_pinned_ids())}",
        f"winget sources: {winget_sources().splitlines()[:3]}",
        f"office: {office_channel_info() or 'n/a'}",
    ]
    if cfg is not None:
        lines += [f"concurrent={cfg.concurrent_updates} sequential={cfg.sequential_updates} "
                  f"silent={cfg.silent_install} verify={cfg.verify_after_update} "
                  f"tray={cfg.minimize_to_tray} bg_hours={cfg.background_check_hours} "
                  f"reminder={cfg.startup_reminder} app_progress={cfg.show_app_progress}"]
    log_path = os.path.join(config_dir(), "app.log")
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-200:]
        lines += ["", "--- app.log (tail) ---", *tail]
    except OSError:
        lines += ["", "--- app.log: not found ---"]
    return "".join(l if l.endswith("\n") else l + "\n" for l in lines)


def export_bundle(path: str) -> None:
    """Zip config + exclusions + app.log tail + winget pins/sources to `path`."""
    import zipfile
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("config.json", "exclusions.json", "app.log"):
            src = os.path.join(config_dir(), name)
            if os.path.isfile(src):
                z.write(src, name)
        try:
            r = subprocess.run(winget_cmd("pin", "list"),
                               capture_output=True, text=True, timeout=60,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            z.writestr("winget-pins.txt", r.stdout or "")
        except Exception:
            pass
        sources = winget_sources()
        if sources:
            z.writestr("winget-sources.txt", sources)


def import_bundle(path: str) -> list[str]:
    """Restore config.json/exclusions.json from a bundle zip (names only,
    no path traversal). Returns restored filenames."""
    import zipfile
    restored = []
    pins_text = ""
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name == "winget-pins.txt":
                pins_text = z.read(name).decode("utf-8", "replace")
                continue
            if name not in ("config.json", "exclusions.json"):
                continue
            dest = os.path.join(config_dir(), name)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(z.read(name))
            restored.append(name)
    # Re-apply winget pins best-effort at the currently installed versions.
    pin_ids = _parse_pinned_ids(pins_text)
    if pin_ids:
        applied = 0
        try:
            installed = {a.get("id"): a for a in get_installed_apps(force=True)}
            for pid in sorted(pin_ids):
                ver = (installed.get(pid) or {}).get("version")
                if ver and pin_package(pid, ver):
                    applied += 1
            restored.append(f"winget pins ({applied}/{len(pin_ids)} re-applied)")
        except Exception:
            restored.append("winget pins (restore skipped)")
    return restored


def pin_package(app_id: str, version: str | None = None) -> bool:
    """Gate a package at its installed version via `winget pin add`.

    Uses `--version <installed>` (a gating pin). Note `--installed
    --blocking` silently creates no pin on winget 1.30, and plain
    `--blocking` pins the *latest* version - both verified live.
    Returns True only if the pin actually appears in `pin list`.
    """
    global _PINNED_CACHE
    cmd = winget_cmd("pin", "add", "--id", app_id, "-e")
    cmd += ["--version", version] if version else ["--installed"]
    cmd += ["--accept-source-agreements", "--disable-interactivity"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        _PINNED_CACHE = None
        return r.returncode == 0 and app_id in get_pinned_ids()
    except (subprocess.SubprocessError, OSError):
        return False


def unpin_package(app_id: str) -> bool:
    """Remove a winget pin; True only if it no longer appears in `pin list`."""
    global _PINNED_CACHE
    try:
        r = subprocess.run(winget_cmd("pin", "remove", "--id", app_id,
                                      "--accept-source-agreements", "--disable-interactivity"),
                           capture_output=True, text=True, timeout=120,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        _PINNED_CACHE = None
        invalidate_caches()
        return r.returncode == 0 and app_id not in get_pinned_ids()
    except (subprocess.SubprocessError, OSError):
        return False


def get_upgrade_list(installed: list[dict], exclusions: list[dict], pinned_ids=None, force=False) -> list[dict]:
    if pinned_ids is None:
        pinned_ids = get_pinned_ids()
    key = ("upgrades",
           tuple(sorted({a.get("id", "") for a in exclusions if isinstance(a, dict)})),
           tuple(sorted(pinned_ids)))
    if not force and (cached := _cache_get(key)) is not None:
        return cached
    result = _get_upgrade_list_uncached(installed, exclusions, pinned_ids)
    _cache_put(key, result)
    return result


def _get_upgrade_list_uncached(installed: list[dict], exclusions: list[dict], pinned_ids=None) -> list[dict]:
    """Apps winget itself says can be upgraded.

    `winget list` also reports packages whose version can't be
    determined (shown by winget as Unknown) and side-by-side
    framework entries; basing "Apps to Update" on `winget upgrade`
    keeps the list to packages winget will actually upgrade.
    Falls back to the list-derived result if the command fails.
    """
    excluded_ids = {a.get("id") for a in exclusions} | {a.get("name") for a in exclusions}
    if pinned_ids is None:
        pinned_ids = get_pinned_ids()
    pinned_ids = set(pinned_ids)
    by_id = {a.get("id"): a for a in installed}
    try:
        result = subprocess.run(
            winget_cmd("upgrade", "--accept-source-agreements"),
            capture_output=True, text=True, timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (subprocess.SubprocessError, OSError):
        return get_update_list(installed, exclusions, pinned_ids=pinned_ids)
    rows = _winget_table_rows(result.stdout)
    if not rows and "No available upgrade" not in result.stdout and "No newer" not in result.stdout:
        return get_update_list(installed, exclusions, pinned_ids=pinned_ids)

    upgrades = []
    for parts in rows:
        app_id = parts[1] if len(parts) > 1 else ""
        # Guard against summary/footer lines ever becoming fake apps.
        if not re.match(r"^[\w.\-+\\]+$", app_id or ""):
            continue
        base = dict(by_id.get(app_id, {}))
        if app_id in excluded_ids or base.get("name") in excluded_ids:
            continue
        available = parts[3] if len(parts) >= 4 else base.get("available", "")
        if not available or available == base.get("version"):
            continue
        base.update({"name": base.get("name") or parts[0], "id": app_id,
                     "version": base.get("version") or (parts[2] if len(parts) > 2 else "Unknown"),
                     "available": available,
                     "source": parts[4] if len(parts) >= 5 else base.get("source", "winget"),
                     "pinned": app_id in pinned_ids})
        upgrades.append(base)
    return upgrades


def _dedupe_apps(apps: list[dict]) -> list[dict]:
    """Drop winget-list duplicates (identical id/version/source),
    preferring a row that carries an available version."""
    best: dict[tuple, dict] = {}
    for a in apps:
        key = (a.get("id"), a.get("version"), a.get("source"))
        if key not in best or (a.get("available") and not best[key].get("available")):
            best[key] = a
    return list(best.values())


def get_installed_apps(force=False):
    if not force and (cached := _cache_get("installed")) is not None:
        return cached
    result = _get_installed_apps_uncached()
    if result:
        _cache_put("installed", result)
    return result


def _get_installed_apps_uncached():
    """Gets a list of installed applications using winget and parses the output."""
    try:
        winget_result = subprocess.run(
            winget_cmd("list", "--accept-source-agreements"),
            capture_output=True, text=True, check=True, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=180,
        )

        # Create a list to store app details
        apps = []
        used_names = set()
        for parts in _winget_table_rows(winget_result.stdout):
            if True:
                if len(parts) < 3:
                    continue  # Skip malformed lines

                winget_name = parts[0]
                if winget_name == "Name":  # Since the name column can still sneak through, hardcoded it out
                    pass
                app_id = parts[1]
                version = parts[2] if parts[2] != '' else 'Unknown'
                available = ''
                source = ''

                if len(parts) >= 5:
                    available = parts[3]
                    source = parts[4]
                elif len(parts) == 4:
                    # Heuristic for version-vs-source
                    if re.match(r"^\d+(\.\d+)*$", parts[3]):
                        available = parts[3]
                    else:
                        source = parts[3]

                resolved_name = winget_name  # names come from `winget list` itself now

                # In case of the ID being malformed, show app in app list but remove all data
                if not app_id or not re.match(r"^[\w\.\-\+]+$", app_id):
                    source = ""
                    available = ""
                    version = "Unknown"

                used_names.add(resolved_name)

                apps.append({
                    "name": resolved_name,
                    "id": app_id,
                    "version": version,
                    "available": available,
                    "source": source
                })

        return _dedupe_apps(apps)

    except subprocess.CalledProcessError:
        return []


def get_update_list(apps_list, exclusions_list, pinned_ids=None):
    """Fallback update list derived from `winget list` data."""
    excluded = {a.get("id") for a in exclusions_list if isinstance(a, dict)} \
        | {a.get("name") for a in exclusions_list if isinstance(a, dict)}
    if pinned_ids is None:
        pinned_ids = get_pinned_ids()
    apps = []
    for app in apps_list:
        # `!= version` guards phantom entries where winget reports an
        # "available" build identical to the installed one.
        if app.get("id") not in excluded and app.get("name") not in excluded \
                and app.get("available") and app["available"] != app.get("version"):
            apps.append({**app, "pinned": app.get("id") in set(pinned_ids)})
    return apps


def resource_path(filename: str) -> str:
    """Path of bundled resources (icon/qss), cwd- and frozen-aware.

    Previously used abspath(".") when unfrozen, so launching from a
    shortcut with a different working directory lost the icon/qss.
    """
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
