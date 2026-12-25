import asyncio
import logging
import os
import subprocess
import sys
import time
from PyQt6.QtWidgets import (QApplication, QListWidget, QPushButton, QVBoxLayout, QWidget, QProgressBar, QTextEdit,
                             QHBoxLayout, QStackedWidget, QGroupBox, QLabel, QListWidgetItem, QSizePolicy,
                             QMessageBox, QDialog, QSplitter, QCheckBox, QSpinBox, QFormLayout,
                             QStyle, QLineEdit, QFileDialog, QPlainTextEdit)
from PyQt6.QtCore import Qt, QRunnable, pyqtSignal, QObject, pyqtSlot, QThreadPool, QSettings, QTimer, QUrl
from PyQt6.QtGui import (QIcon, QFont, QColor, QMouseEvent, QDesktopServices,
                         QShortcut, QKeySequence, QGuiApplication, QPixmap, QPainter)
from PyQt6.QtWidgets import QSystemTrayIcon, QMenu
import gui_functions
from config import APP_VERSION, AppConfig, load_config, save_config
from updater import UpdateManager


class AsyncSignals(QObject):
    finished = pyqtSignal()
    error = pyqtSignal(str)


class AsyncWorker(QRunnable):
    def __init__(self, async_func, *args):
        super().__init__()
        self.async_func = async_func
        self.args = args
        self.signals = AsyncSignals()

    @pyqtSlot()
    def run(self):
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self.async_func(*self.args))
        except Exception as e:
            self.signals.error.emit(str(e))
            print(f"AsyncWorker error: {e}")
        finally:
            self.signals.finished.emit()


class _RefreshSignals(QObject):
    done = pyqtSignal(object)  # (apps_list, updates_list)


class _RefreshWorker(QRunnable):
    """Re-query winget off the GUI thread (background/tray refresh)."""

    def __init__(self, exclusions, force=False):
        super().__init__()
        self.exclusions = exclusions
        self.force = force
        self.signals = _RefreshSignals()

    @pyqtSlot()
    def run(self):
        try:
            apps = gui_functions.get_installed_apps(force=self.force)
            updates = gui_functions.get_upgrade_list(apps, self.exclusions, force=self.force) if apps else []
        except Exception as e:  # noqa: BLE001 - background refresh must never crash the app
            print(f"background refresh failed: {e}")
            apps, updates = [], []
        self.signals.done.emit((apps, updates))


class _ShowSignals(QObject):
    done = pyqtSignal(str, str)  # app name, winget show text


class _ShowWorker(QRunnable):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.signals = _ShowSignals()

    @pyqtSlot()
    def run(self):
        text = gui_functions.show_package(self.app.get("id", "")) if self.app.get("id") else ""
        self.signals.done.emit(self.app.get("name", "Unknown"), text)


_STATUS_COLORS = {
    "verified": "#2ecc71", "pending": "#9db8bd", "unverified": "#e67e22",
    "admin": "#e67e22", "blocked": "#b0b0b0", "failed": "#e74c3c", "restart": "#f39c12",
}
_STATUS_ICONS: dict[str, QIcon] = {}


def _status_icon(kind: str) -> QIcon:
    """Small colored-dot icon for per-app status in the lists."""
    if kind not in _STATUS_ICONS:
        pix = QPixmap(16, 16)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(_STATUS_COLORS.get(kind, "#999999")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(3, 3, 10, 10)
        painter.end()
        _STATUS_ICONS[kind] = QIcon(pix)
    return _STATUS_ICONS[kind]


REMINDER_RUN_VALUE = "SoftwareUpdaterReminder"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _reminder_run_command():
    """Run-key command for the logon reminder, or None outside the frozen
    app (source/dev mode must not register a python.exe entry)."""
    if not getattr(sys, "frozen", False):
        return None
    return f'"{sys.executable}" --start-in-tray'


def _set_run_value(name, command):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                       winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)


def _delete_run_value(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def register_startup_reminder(command=None):
    """Register/refresh the logon Run entry. False = skipped (source mode)."""
    cmd = command if command is not None else _reminder_run_command()
    if not cmd:
        return False
    _set_run_value(REMINDER_RUN_VALUE, cmd)
    return True


def unregister_startup_reminder():
    _delete_run_value(REMINDER_RUN_VALUE)


class _SelfUpdateSignals(QObject):
    available = pyqtSignal(str)  # release URL, or "" if up to date / check failed


class _SelfUpdateWorker(QRunnable):
    """Check GitHub Releases for a newer app version (silent on failure)."""

    def __init__(self, current_version):
        super().__init__()
        self.current = current_version
        self.signals = _SelfUpdateSignals()

    @pyqtSlot()
    def run(self):
        url = ""
        try:
            import json as _json
            import urllib.request
            req = urllib.request.Request(
                "https://api.github.com/repos/cyclonicalperson/software-updater/releases/latest",
                headers={"User-Agent": "SoftwareUpdater"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = _json.loads(resp.read().decode("utf-8", "replace"))
            def parts(v):
                return tuple(int(p) for p in v.lstrip("vV").replace("-", ".").split(".") if p.isdigit())
            if parts(data.get("tag_name", "")) > parts(self.current):
                url = data.get("html_url", "")
        except Exception:
            url = ""
        self.signals.available.emit(url)


DOUBLE_CLICK_MS = 250  # shorter than the platform default (~400ms)


class ToggleDeselectListWidget(QListWidget):
    """Click selected entry = unselect; fast double-click = details.

    Timing rules (the two gestures share the same clicks):
    - second press on the selected item *within* DOUBLE_CLICK_MS of the
      first leaves selection intact so the double-click (details) fires;
    - second press *after* that window unselects, and suppresses any
      trailing double-click signal from the platform interval.
    Checkbox clicks are exempt (they toggle the check state).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_item = None
        self._last_press_t = 0.0
        self._just_deselected = False

    def _on_checkbox(self, item, pos) -> bool:
        if not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            return False
        # The check indicator sits at the item's left edge; anything
        # within indicator-width + spacing of it is a checkbox click.
        rect = self.visualItemRect(item)
        indicator = self.style().pixelMetric(
            QStyle.PixelMetric.PM_IndicatorWidth, None, self)
        spacing = self.style().pixelMetric(
            QStyle.PixelMetric.PM_CheckBoxLabelSpacing, None, self)
        return pos.x() <= rect.left() + indicator + spacing

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            import time as _time
            item = self.itemAt(event.pos())
            now = _time.monotonic()
            if item is not None and item in self.selectedItems() \
                    and not self._on_checkbox(item, event.pos()):
                fast_second = (self._last_item is item
                               and (now - self._last_press_t) * 1000 < DOUBLE_CLICK_MS)
                self._last_item, self._last_press_t = item, now
                if fast_second:
                    # Let the double-click (details) happen: keep selection.
                    self._just_deselected = False
                    super().mousePressEvent(event)
                    return
                self._just_deselected = True
                self.clearSelection()
                self.setCurrentRow(-1)
                event.accept()
                return
            self._last_item, self._last_press_t = item, now
            self._just_deselected = False
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if self._just_deselected:
            self._just_deselected = False
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _SpinLineEdit(QLineEdit):
    """Line edit inside _SpinBox: selects its text after a click/focus.

    (Filtering the line edit's events from the spin box subclass
    crashed on show under the app stylesheet; handling it here is safe.)
    """

    def mousePressEvent(self, event: QMouseEvent):
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            QTimer.singleShot(0, self.selectAll)

    def focusOutEvent(self, event):
        self.deselect()
        super().focusOutEvent(event)


class _SpinBox(QSpinBox):
    """Spin box whose value is selected on focus/click, ready to type over.

    Selection is deferred to the next event-loop tick: on a mouse press
    the line edit first places the cursor (clearing any selection), and
    the deferred selectAll then re-selects the whole value. (Filtering
    the inner QLineEdit's events from a subclass turned out to crash
    on show with the app stylesheet - focus-based selection avoids it.)
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLineEdit(_SpinLineEdit(self))

    def focusOutEvent(self, event):
        # Clicking away / tabbing out clears the selection again.
        if self.lineEdit():
            self.lineEdit().deselect()
        super().focusOutEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.lineEdit():
            QTimer.singleShot(0, self.lineEdit().selectAll)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        if hasattr(QGuiApplication, "setDoubleClickInterval"):
            QGuiApplication.setDoubleClickInterval(DOUBLE_CLICK_MS)
        self.setWindowTitle("Software Updater")
        self.setGeometry(100, 100, 600, 565)
        self.setWindowIcon(QIcon(gui_functions.resource_path("icon.ico")))

        # Persistent config + UI state, centralized in config.json.
        # Migrate any legacy QSettings (registry) state once, then clear it.
        self.config: AppConfig = load_config()
        legacy = QSettings("Arsenijevic Dev", "Software Updater")
        if not self.config.ui_window_geometry and legacy.value("window_geometry") is not None:
            self.config.ui_window_geometry = bytes(legacy.value("window_geometry").toBase64()).decode()
        if not self.config.ui_splitter_state and legacy.value("splitter_state") is not None:
            self.config.ui_splitter_state = bytes(legacy.value("splitter_state").toBase64()).decode()
        if legacy.value("last_tab") is not None:
            self.config.last_tab = int(legacy.value("last_tab", 0))
        for k in legacy.allKeys():
            legacy.remove(k)
        legacy.sync()
        self.tray_notify = None  # callable(title,msg) set by _apply_tray()
        self.tray_icon = None
        self._tray_window = None  # FramelessWindow, attached in __main__
        self._start_in_tray = False  # set from --start-in-tray in __main__
        if self.config.startup_reminder:
            # Repair a stale path (exe moved) on every enabled launch.
            register_startup_reminder()

        # Exclusions load instantly (local file); app lists are fetched
        # asynchronously after the window shows (see refresh at end of
        # __init__) so startup never freezes on winget calls.
        self.exclusions_list = gui_functions.load_exclusions()
        self.apps_list: list[dict] = []
        self.updates_list: list[dict] = []
        self._startup_refresh = True
        self._filter_text = ""

        # Set up variables for QThread
        self.threadpool = QThreadPool()
        self.manager = None  # Placeholder for check_updates()
        self.updating = False  # True only while an update run is live
        self.last_attempted: list[dict] = []  # for post-update verification
        self.last_outcomes: dict[str, str] = {}  # name -> installer-reported status
        self._app_status: dict[str, str] = {}  # app id -> status kind for list icons
        self._pending_verify: list[dict] = []  # installer-success apps to re-check shortly
        self._pending_recheck = False

        # Stylize the UI
        self._init_ui()
        self.load_styles()
        if not gui_functions.is_elevated():
            self._log(
                "<font color='#9db8bd'>Tip: not elevated - most updates still work; "
                "ones needing admin will say so.</font>")
        self._apply_font_size()
        if self.config.high_contrast:
            self._apply_high_contrast(True)
        # Shortcuts: Ctrl+F filter, F5 refresh
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(
            lambda: (self.filter_edit.setFocus(), self.filter_edit.selectAll()))
        QShortcut(QKeySequence("F5"), self).activated.connect(lambda: self.refresh_lists_background(force=True))
        # Initial async app-list fetch (window is already usable)
        self._log("<font color='#9db8bd'>Checking installed apps and updates...</font>")
        self._show_loading_placeholders()
        self.refresh_lists_background()
        # Background refresh timer (optional) + app self-update check.
        self._bg_timer = QTimer(self)
        self._bg_timer.timeout.connect(self.refresh_lists_background)
        self._apply_background_timer()
        if self.config.check_for_app_updates:
            worker = _SelfUpdateWorker(APP_VERSION)
            worker.signals.available.connect(self._on_app_update_available)
            self.threadpool.start(worker)

    def _apply_filter(self, text=""):
        self._filter_text = (text or "").strip().lower()
        if not hasattr(self, "view_widgets"):
            return
        for key, view in self.view_widgets.items():
            widget = view.findChild(QListWidget)
            for i in range(widget.count()):
                item = widget.item(i)
                hidden = bool(self._filter_text) and self._filter_text not in item.text().lower()
                app = item.data(Qt.ItemDataRole.UserRole) or {}
                if key == "installed" and isinstance(app, dict) and app.get("source", "") == "" \
                        and not self.config.show_unsupported:
                    hidden = True
                item.setHidden(hidden)

    def _apply_font_size(self):
        font = QFont("Arial", int(self.config.ui_font_size or 10))
        self.status_box.setFont(font)
        for view in getattr(self, "view_widgets", {}).values():
            w = view.findChild(QListWidget)
            if w:
                w.setFont(font)

    def _apply_high_contrast(self, enabled):
        if enabled:
            self.setStyleSheet(self.styleSheet() + """
                QListWidget { color: #ffffff; }
                QGroupBox::title { color: #4de3ea; }
                QPushButton:disabled { color: #cfcfcf; background-color: #555555; }
            """)
        else:
            self.load_styles()
            self._apply_font_size()

    def _repair_sources(self):
        self._log("<font color='#9db8bd'>Updating winget sources...</font>")
        result: list = []

        async def _run():
            result.append(await asyncio.to_thread(gui_functions.repair_sources))

        def _done():
            gui_functions.invalidate_caches()
            rc, out = result[0] if result else (-1, "")
            color = "green" if rc == 0 else "red"
            self._log(f"<font color='{color}'>Source update finished (rc={rc}).</font>")
            if out:
                self._log(f"<font color='#9db8bd'>{out.splitlines()[-1] if out.splitlines() else ''}</font>")
            self.refresh_lists_background(force=True)

        w = AsyncWorker(_run)
        w.signals.finished.connect(_done)
        w.signals.error.connect(lambda m: self._log(f"<font color='red'>Source update failed: {m}</font>"))
        self.threadpool.start(w)

    def copy_diagnostics(self):
        QApplication.clipboard().setText(gui_functions.collect_diagnostics(self.config))
        self._log("<font color='#9db8bd'>Diagnostics copied to clipboard.</font>")

    def _show_app_details(self, item):
        app = item.data(Qt.ItemDataRole.UserRole) or {}
        if not isinstance(app, dict) or not app.get("id") or not app.get("source"):
            # Unsupported (ARP/MSIX) entries: winget show would only error.
            QMessageBox.information(self, "App details",
                                    f"{app.get('name', item.text())}\nVersion: {app.get('version', 'Unknown')}\n"
                                    f"ID: {app.get('id', '-')}\n"
                                    f"This app isn't known to winget as an installable package, "
                                    f"so it can't be auto-updated.")
            return
        self._log(f"<font color='#9db8bd'>Loading details for {app['name']}…</font>")
        worker = _ShowWorker(app)
        worker.signals.done.connect(
            lambda name, text: self._show_details_dialog(name, app, text))
        self.threadpool.start(worker)

    def _toggle_pin(self, app, currently_pinned):
        result: list = []

        async def _run():
            if currently_pinned:
                result.append(await asyncio.to_thread(gui_functions.unpin_package, app.get("id")))
            else:
                result.append(await asyncio.to_thread(
                    gui_functions.pin_package, app.get("id"), app.get("version")))

        def _done():
            gui_functions.invalidate_caches()
            ok = result[0] if result else False
            verb = "Unpinned" if currently_pinned else "Pinned"
            color = "green" if ok else "red"
            self._log(f"<font color='{color}'>{verb} {app.get('name')} via winget (ok={ok}).</font>")
            self.refresh_lists_background(force=True)

        w = AsyncWorker(_run)
        w.signals.finished.connect(_done)
        self.threadpool.start(w)

    def _show_context_menu(self, widget, pos):
        item = widget.itemAt(pos)
        if item is None:
            return
        widget.setCurrentItem(item)
        app = item.data(Qt.ItemDataRole.UserRole) or {}
        menu = QMenu(self)
        menu.addAction("Details...", lambda: self._show_app_details(item))
        if isinstance(app, dict) and app.get("id") and app.get("source"):
            is_pinned = bool(app.get("pinned")) or app.get("id") in gui_functions.get_pinned_ids()
            menu.addAction("Unpin (winget)" if is_pinned else "Pin at installed version",
                           lambda: self._toggle_pin(app, is_pinned))
        if self.stack.currentIndex() == 1:
            menu.addAction("Restore Updates", self.include_app)
        elif isinstance(app, dict) and app.get("name"):
            menu.addAction("Skip Updates", self.exclude_app)
        menu.exec(widget.mapToGlobal(pos))

    def _show_details_dialog(self, name, app, winget_text):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{name} - details")
        dialog.resize(560, 420)
        layout = QVBoxLayout(dialog)
        header = QLabel(f"Version: {app.get('version', 'Unknown')}   "
                        f"Available: {app.get('available') or '-'}   "
                        f"Source: {app.get('source') or 'not supported'}   ID: {app.get('id', '')}")
        header.setWordWrap(True)
        layout.addWidget(header)
        text = QPlainTextEdit(winget_text or "(winget returned no details)")
        text.setReadOnly(True)
        layout.addWidget(text)
        row = QHBoxLayout()
        if app.get("id") and app.get("source"):
            is_pinned = bool(app.get("pinned")) or app.get("id") in gui_functions.get_pinned_ids()
            pin_btn = QPushButton("Unpin (winget)" if is_pinned else "Pin at installed version")
            pin_btn.clicked.connect(lambda: (self._toggle_pin(app, is_pinned), dialog.accept()))
            row.addWidget(pin_btn)
        logs_btn = QPushButton("Open winget logs")
        logs_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(gui_functions.winget_log_dir())))
        app_log_btn = QPushButton("Open app log")
        app_log_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(os.path.join(gui_functions.config_dir(), "app.log"))))
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.accept)
        row.addWidget(logs_btn); row.addWidget(app_log_btn); row.addWidget(close_btn)
        layout.addLayout(row)
        gui_functions.darken_titlebar(dialog)
        dialog.exec()

    def _log(self, html):
        """Append one timestamped line to the user-facing log."""
        stamp = time.strftime("%H:%M:%S")
        self.status_box.append(f"<font color='#777777'>{stamp}</font>  {html}")

    def _apply_background_timer(self):
        hours = int(self.config.background_check_hours or 0)
        if hours > 0:
            self._bg_timer.start(hours * 60 * 60 * 1000)
        else:
            self._bg_timer.stop()
        self._apply_tray()

    # --- system tray (live-created/removed with config) -------------------------
    def attach_tray_window(self, window):
        """Give _apply_tray() the frameless top-level window (set in __main__)."""
        self._tray_window = window
        if self.tray_icon is not None:
            self.tray_icon.setParent(window)

    def _tray_show_window(self):
        w = self._tray_window
        target = w or self
        target.showNormal()
        target.raise_()
        target.activateWindow()

    def _apply_tray(self):
        """Create the tray icon when any tray-backed feature is on, remove
        it when all are off — in-session, no restart (spec)."""
        needed = bool(self.config.minimize_to_tray
                      or int(self.config.background_check_hours or 0) > 0
                      or self.config.startup_reminder
                      or self._start_in_tray)
        if needed and self.tray_icon is None and QSystemTrayIcon.isSystemTrayAvailable():
            tray = QSystemTrayIcon(QIcon(gui_functions.resource_path("icon.ico")),
                                   self._tray_window or self)
            menu = QMenu()
            menu.addAction("Open Software Updater",
                           lambda: (self._tray_show_window(), self.refresh_lists_background()))
            menu.addAction("Check for updates now",
                           lambda: self.refresh_lists_background(force=True))

            def _quit():
                if self._tray_window is not None:
                    self._tray_window.force_quit = True
                    self._tray_window.close()
                QApplication.quit()

            menu.addAction("Quit", _quit)
            tray.setContextMenu(menu)
            tray.setToolTip("Software Updater (running in background)"
                            if self.config.startup_reminder else "Software Updater")
            tray.activated.connect(
                lambda r: r in (QSystemTrayIcon.ActivationReason.DoubleClick,
                                QSystemTrayIcon.ActivationReason.Trigger)
                and self._tray_show_window())
            tray.show()
            self.tray_icon = tray
            self.tray_notify = tray.showMessage
        elif not needed and self.tray_icon is not None:
            self.tray_icon.hide()
            self.tray_icon.deleteLater()
            self.tray_icon = None
            self.tray_notify = None

    def _apply_startup_reminder(self):
        if self.config.startup_reminder:
            if register_startup_reminder():
                self._log("<font color='#9db8bd'>Logon reminder on: the app "
                          "will start hidden in the tray at Windows logon.</font>")
            else:
                self._log("<font color='orange'>Logon reminder recorded, but "
                          "not registered (only the packaged .exe can "
                          "register its logon entry).</font>")
        else:
            unregister_startup_reminder()
            self._log("<font color='#9db8bd'>Logon reminder off; startup entry removed.</font>")

    def _show_loading_placeholders(self):
        """Visible loading rows while the first check runs (no blank lists)."""
        for key, text in (("updates", "Checking for updates..."),
                          ("installed", "Loading installed apps...")):
            widget = self.view_widgets[key].findChild(QListWidget)
            widget.clear()
            item = QListWidgetItem(text)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            font = item.font(); font.setItalic(True); item.setFont(font)
            item.setForeground(QColor("#888888"))
            widget.addItem(item)

    def _set_app_status(self, app_id, kind):
        if not app_id:
            return
        self._app_status[app_id] = kind
        icon = _status_icon(kind)
        for key in ("updates", "installed"):
            widget = self.view_widgets[key].findChild(QListWidget)
            for i in range(widget.count()):
                item = widget.item(i)
                app = item.data(Qt.ItemDataRole.UserRole) or {}
                if isinstance(app, dict) and app.get("id") == app_id:
                    item.setIcon(icon)
                    item.setToolTip(f"Status: {kind}")

    def refresh_lists_background(self, force=False):
        """Re-query winget on a thread; used by the timer and tray restore."""
        if self.updating:
            return
        worker = _RefreshWorker(self.exclusions_list, force=force)
        worker.signals.done.connect(self._apply_refreshed_lists)
        self.threadpool.start(worker)

    def _checked_update_ids(self) -> set:
        widget = self.view_widgets["updates"].findChild(QListWidget)
        ids = set()
        for i in range(widget.count()):
            item = widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                app = item.data(Qt.ItemDataRole.UserRole) or {}
                if app.get("id"):
                    ids.add(app["id"])
        return ids

    def _restore_checked(self, ids):
        if not ids:
            return
        widget = self.view_widgets["updates"].findChild(QListWidget)
        for i in range(widget.count()):
            item = widget.item(i)
            app = item.data(Qt.ItemDataRole.UserRole) or {}
            if app.get("id") in ids:
                item.setCheckState(Qt.CheckState.Checked)

    def _apply_refreshed_lists(self, data):
        apps, updates = data
        if not apps:
            if self._startup_refresh:
                self._startup_refresh = False
                for key in ("updates", "installed"):
                    self.view_widgets[key].findChild(QListWidget).clear()
                self._log("<font color='red'>Could not load apps - winget unavailable or failed; "
                          "see app.log. Press F5 to retry.</font>")
            return
        startup = self._startup_refresh
        self._startup_refresh = False
        became = len(updates) - len(self.updates_list)
        keep_checked = self._checked_update_ids()
        self.apps_list, self.updates_list = apps, updates
        self._rebuild_list("updates", updates, with_versions=True)
        self._restore_checked(keep_checked)
        self._rebuild_list("installed", apps, with_versions=True)
        self.update_button_states()
        if startup:
            self._log(
                f"<font color='#9db8bd'>Found {len(apps)} installed apps, {len(updates)} update(s) available.</font>")
            # Hidden logon-reminder launch: the balloon is the whole point.
            if self._start_in_tray and updates and self.tray_notify:
                self.tray_notify("Software Updater", f"{len(updates)} update(s) available.")
        else:
            self._log(f"<font color='#9db8bd'>Background check: {len(updates)} update(s) available.</font>")
            if became > 0 and self.tray_notify:
                self.tray_notify("Software Updater", f"{len(updates)} update(s) available.")
        if self._pending_recheck:
            self._pending_recheck = False
            self._evaluate_pending(apps, updates)

    def _recheck_pending(self):
        self._pending_recheck = True
        self.refresh_lists_background()

    def _evaluate_pending(self, apps, updates):
        pending, self._pending_verify = self._pending_verify, []
        if not pending:
            return
        still_ids = {u.get("id") for u in updates}
        by_id = {a.get("id"): a for a in apps}
        still_pins = []
        for p in pending:
            if p["id"] in still_ids:
                self._set_app_status(p["id"], "unverified")
                self._log(
                    f"<font color='orange'><b>Still unverified:</b> {p['name']} - "
                    f"winget still shows the update (vendor updater not applying it).</font>")
                still_pins.append((p["id"], p.get("version")))
            else:
                self._set_app_status(p["id"], "verified")
                now = by_id.get(p["id"], {})
                self._log(
                    f"<font color='green'><b>Verified after delay:</b> {p['name']} "
                    f"now at {now.get('version', '?')} (staged install completed).</font>")
        if still_pins:
            self._offer_pinning(still_pins,
                                "still show an update after installing, re-checking, and a user-scope retry")

    def _offer_pinning(self, pins, reason):
        """Ask to gate packages at their installed version via winget pin."""
        reply = gui_functions.question(
            self, "Pin these packages?",
            f"{len(pins)} package(s) {reason}. "
            f"Pin them at their installed version so winget stops offering those updates? "
            f"(You can remove pins with 'winget pin remove'.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            async def _pin_all(pins=list(pins)):
                for pid, pver in pins:
                    if not pid:
                        continue
                    ok = await asyncio.to_thread(gui_functions.pin_package, pid, pver)
                    if not ok:
                        logging.warning(f"pin failed for {pid}@{pver}")
            w = AsyncWorker(_pin_all)
            w.signals.finished.connect(
                lambda: (self._log(
                    "<font color='#9db8bd'>Pins applied via winget; refreshing lists…</font>"),
                    self.refresh_lists_background()))
            self.threadpool.start(w)

    def _on_app_update_available(self, url):
        if not url:
            return
        self._log(
            "<font color='#9db8bd'>A newer Software Updater version is available.</font>")
        reply = gui_functions.question(
            self, "Update available",
            f"Software Updater {APP_VERSION} is installed. A newer version is available - open the release page?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            from PyQt6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(url))

    def load_styles(self):
        """Loads the app's CSS from gui_styles.qss onto the QApplication,
        so top-level dialogs/message boxes (which don't inherit a
        parent widget's stylesheet) are styled too."""
        qss_path = gui_functions.resource_path("gui_styles.qss")
        with open(qss_path, "r", encoding="utf-8") as f:
            qss = f.read()
        if app := QApplication.instance():
            app.setStyleSheet(qss)
        self.setStyleSheet(qss)

    def _init_ui(self):
        """Initializes all the GUI elements."""
        central_widget = QWidget()
        main_layout = QVBoxLayout()

        # Navigation Bar
        nav_layout = QHBoxLayout()
        self.nav_buttons = {}

        for i, (text, target_index) in enumerate({
            "Available Updates": 0, "Skipped Updates": 1, "Installed Apps": 2
        }.items()):
            btn = QPushButton(text)
            btn.setProperty("navButton", True)
            btn.clicked.connect(lambda _, idx=target_index, button=btn: self.switch_view(idx, button))
            self.nav_buttons[text] = btn
            nav_layout.addWidget(btn)

        main_layout.addLayout(nav_layout)

        # Filter across all three lists (Ctrl+F)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter apps…  (Ctrl+F)")
        self.filter_edit.textChanged.connect(self._apply_filter)
        main_layout.addWidget(self.filter_edit)

        # Stack of Views
        self.stack = QStackedWidget()
        self.view_widgets = {"updates": self.create_list_view("Apps to Update", self.updates_list),
                             "excluded": self.create_list_view("Skipped Updates", self.exclusions_list),
                             "installed": self.create_list_view("Installed Apps", self.apps_list)}

        self.stack.addWidget(self.view_widgets["updates"])
        self.stack.addWidget(self.view_widgets["excluded"])
        self.stack.addWidget(self.view_widgets["installed"])

        # Resizable split: app list (top) vs. controls+log (bottom).
        # Drag the handle to resize; the split is remembered (QSettings).
        # The bottom pane is a container so the buttons stay between the
        # list and the log, as before.
        bottom_widget = QWidget()
        self.bottom_layout = QVBoxLayout(bottom_widget)
        self.bottom_layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(self.stack)
        self.splitter.addWidget(bottom_widget)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        main_layout.addWidget(self.splitter)

        # === Row 1 ===
        button_row1 = QHBoxLayout()

        # Skip Updates button
        self.toggle_btn = QPushButton("Skip Updates for Selected App")
        self.toggle_btn.hide()  # Hidden at app start
        self.toggle_btn.clicked.connect(self.update_button_states)
        self.toggle_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)  # Make it expandable

        button_row1.addWidget(self.toggle_btn)
        self.bottom_layout.addLayout(button_row1)

        # === Row 2 ===
        button_row2 = QHBoxLayout()

        # Update Selected Apps button
        self.selected_btn = QPushButton("Update Selected Apps")
        self.selected_btn.setEnabled(False)
        self.selected_btn.clicked.connect(self.update_selected_apps)
        button_row2.addWidget(self.selected_btn)

        # Update All Apps button
        self.start_btn = QPushButton("Update All Apps")
        self.start_btn.clicked.connect(lambda: self.start_update(self.updates_list, confirm=True))
        button_row2.addWidget(self.start_btn)

        # Stop Updates button
        self.stop_btn = QPushButton("Stop Update Process")
        self.stop_btn.clicked.connect(self.stop_updates)
        self.stop_btn.hide()  # Hidden at app start
        button_row2.addWidget(self.stop_btn)

        self.bottom_layout.addLayout(button_row2)

        # Progress bar and settings row
        settings_layout = QHBoxLayout()

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)

        # Settings button
        self.settings_btn = QPushButton()
        self.settings_btn.setIcon(QIcon(gui_functions.resource_path("settings.ico")))
        self.settings_btn.setToolTip("Open Settings")
        self.settings_btn.setFixedSize(24, 24)
        self.settings_btn.clicked.connect(self.open_settings_dialog)

        settings_layout.addWidget(self.progress_bar)
        settings_layout.addWidget(self.settings_btn)
        self.bottom_layout.addLayout(settings_layout)

        # Per-app progress strip (under the overall bar; hidden when idle).
        # One busy bar per in-flight app with phase label + elapsed timer.
        self._strip_rows: dict[str, dict] = {}
        self.progress_strip = QWidget()
        self.progress_strip.setObjectName("ProgressStrip")
        strip_layout = QVBoxLayout(self.progress_strip)
        strip_layout.setContentsMargins(0, 2, 0, 2)
        strip_layout.setSpacing(3)
        self._strip_more_label = QLabel("")
        self._strip_more_label.setObjectName("StripMoreLabel")
        self._strip_more_label.hide()
        strip_layout.addWidget(self._strip_more_label)
        self.progress_strip.hide()
        self._strip_timer = QTimer(self)
        self._strip_timer.timeout.connect(self._strip_tick)
        self.bottom_layout.addWidget(self.progress_strip)

        # Status box (log) lives in the splitter's bottom pane: no more
        # fixed 25%-of-height cap, the user drags the splitter handle.
        self.status_box = QTextEdit()
        self.status_box.document().setMaximumBlockCount(500)
        self.status_box.setReadOnly(True)
        self.status_box.setFont(QFont("Arial", 10))
        self.bottom_layout.addWidget(self.status_box)

        central_widget.setLayout(main_layout)
        self.setLayout(main_layout)
        if self.config.ui_splitter_state:
            from PyQt6.QtCore import QByteArray
            self.splitter.restoreState(QByteArray.fromBase64(self.config.ui_splitter_state.encode()))
        self.stack.setCurrentIndex(int(self.config.last_tab))

        # Connect selection change signals to update the button states
        self.view_widgets["installed"].findChild(QListWidget).selectionModel().selectionChanged.connect(
            self.update_button_states)
        self.view_widgets["updates"].findChild(QListWidget).selectionModel().selectionChanged.connect(
            self.update_button_states)
        self.view_widgets["excluded"].findChild(QListWidget).selectionModel().selectionChanged.connect(
            self.update_button_states)

        # Activate the remembered tab (defaults to the first)
        idx = self.stack.currentIndex()
        self.switch_view(idx, list(self.nav_buttons.values())[idx])

        # Initial call to update button states when the app starts
        self.update_button_states()

    def create_list_view(self, title, data_list):
        """Creates the lists for the QStackWidget."""
        box = QGroupBox(title)
        layout = QVBoxLayout()
        list_widget = ToggleDeselectListWidget()
        list_widget.setFont(QFont("Arial", int(self.config.ui_font_size or 10)))
        list_widget.itemDoubleClicked.connect(self._show_app_details)
        list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        list_widget.customContextMenuRequested.connect(
            lambda pos, w=list_widget: self._show_context_menu(w, pos))

        for app in data_list:
            if isinstance(app, dict):  # Ensure app is a dictionary
                name = app.get("name", "Unknown")
                version = app.get("version", "Unknown")
                available_version = app.get("available", "Unknown")
            else:
                # Handle the case where `app` is not a dictionary
                name = version = available_version = "Invalid data"

            # Format the list entries
            if title == "Apps to Update":
                text = f"{name} - {version} -> {available_version}"
            elif title == "Installed Apps":
                text = f"{name} - {version}"
            else:
                text = name

            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, app)

            # Set checkbox only for update list
            if title == "Apps to Update":
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)

            # If updates are not supported, visually denote that
            if app.get("source", "") == "":
                font = item.font()
                font.setItalic(True)
                item.setFont(font)
                item.setBackground(QColor("#4e1e1e"))
                if title == "Installed Apps" and not self.config.show_unsupported:
                    item.setHidden(True)

            list_widget.addItem(item)

        if title == "Apps to Update":
            list_widget.itemChanged.connect(self.update_button_states)

        layout.addWidget(list_widget)
        list_widget.sortItems(Qt.SortOrder.AscendingOrder)
        box.setLayout(layout)
        return box

    def switch_view(self, index, button):
        """Switches which list (and associated button) is currently active in the GUI."""
        # Remove the 'active' property from all buttons
        for btn in self.nav_buttons.values():
            btn.setProperty("active", False)
            btn.setStyleSheet(btn.styleSheet())  # Update styles to remove active styling

        # Set the clicked button as active
        button.setProperty("active", True)
        button.setStyleSheet(button.styleSheet())  # Apply active state styling

        # Clear the selection in the current list view before switching
        current_view = list(self.view_widgets.values())[self.stack.currentIndex()]
        current_list_widget = current_view.findChild(QListWidget)
        current_list_widget.clearSelection()

        # Switch the view
        self.stack.setCurrentIndex(index)
        self.config.last_tab = index
        save_config(self.config)
        self.update_button_states()

    def get_selected_item(self, index):
        """Returns which app is selected in the index's list."""
        if index == 0:  # Available Updates
            return self.view_widgets["updates"].findChild(QListWidget).selectedItems()
        elif index == 1:  # Excluded Apps
            return self.view_widgets["excluded"].findChild(QListWidget).selectedItems()
        elif index == 2:  # Installed Apps
            return self.view_widgets["installed"].findChild(QListWidget).selectedItems()
        return None

    def update_button_states(self):
        """Updates which buttons can be pressed and adjusts the button text."""
        current_index = self.stack.currentIndex()
        selected_item = self.get_selected_item(current_index)

        # Hide/Show the toggle button based on selection
        if selected_item:
            self.toggle_btn.show()
        else:
            self.toggle_btn.hide()

        # Change toggle button text based on view
        if current_index == 1:  # Excluded Apps
            self.toggle_btn.setText("Restore Updates for Selected App")
            self.toggle_btn.clicked.disconnect()
            self.toggle_btn.clicked.connect(self.include_app)
        else:
            self.toggle_btn.setText("Skip Updates for Selected App")
            self.toggle_btn.clicked.disconnect()
            self.toggle_btn.clicked.connect(self.exclude_app)

        # Enable "Start Updates" if there are real, unpinned updates
        self.start_btn.setEnabled(any(not a.get("pinned") for a in self.updates_list))

        # Enable "Update Selected Apps" if at least one checkbox is checked
        update_list = self.view_widgets["updates"].findChild(QListWidget)
        has_checked = any(update_list.item(i).checkState() == Qt.CheckState.Checked for i in range(update_list.count()))
        self.selected_btn.setEnabled(has_checked)

    def exclude_app(self):
        """Moves an app from the installed apps/available updates lists to the excluded apps list."""
        selected_item = self.get_selected_item(self.stack.currentIndex())[0]

        if selected_item:
            # Fetch the app with all of it's data
            app = selected_item.data(Qt.ItemDataRole.UserRole)
            if app:
                app_name = app.get("name")

                # Remove from updates list if present
                self.updates_list = [a for a in self.updates_list if a.get("name") != app_name]
                updates_widget = self.view_widgets["updates"].findChild(QListWidget)
                for i in range(updates_widget.count()):
                    if updates_widget.item(i).data(Qt.ItemDataRole.UserRole).get("name") == app_name:
                        updates_widget.takeItem(i)
                        break

                # Only add to exclusions if not already there
                if app_name not in [a["name"] for a in self.exclusions_list]:
                    self.exclusions_list.append(app)
                    gui_functions.save_exclusions(self.exclusions_list)

                    exclusions_widget = self.view_widgets["excluded"].findChild(QListWidget)
                    item = QListWidgetItem(app_name)
                    item.setData(Qt.ItemDataRole.UserRole, app)
                    exclusions_widget.addItem(item)
                    exclusions_widget.sortItems(Qt.SortOrder.AscendingOrder)

                self.update_button_states()

    def include_app(self):
        """Moves an app from the excluded apps list back to the installed apps/available updates lists."""
        exclusions_widget = self.view_widgets["excluded"].findChild(QListWidget)
        selected_item = exclusions_widget.selectedItems()[0] if exclusions_widget.selectedItems() else None

        if selected_item:
            # Fetch the app with all of it's data
            app = selected_item.data(Qt.ItemDataRole.UserRole)
            app_name = app.get("name")

            # Remove from exclusions list
            self.exclusions_list = [a for a in self.exclusions_list if a.get("name") != app_name]
            exclusions_widget.takeItem(exclusions_widget.row(selected_item))

            if app.get("available"):
                # Add back to updates list if it has an update
                if app_name not in [a.get("name") for a in self.updates_list]:
                    self.updates_list.append(app)

                updates_widget = self.view_widgets["updates"].findChild(QListWidget)
                item = QListWidgetItem(f"{app_name} - {app['version']} -> {app['available']}")
                item.setData(Qt.ItemDataRole.UserRole, app)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                updates_widget.addItem(item)
                updates_widget.sortItems(Qt.SortOrder.AscendingOrder)

            gui_functions.save_exclusions(self.exclusions_list)
            self.update_button_states()

    def _preflight_elevation(self, clean_updates):
        """Warn/queue apps that needed administrator privileges last time.

        History-driven (winget exposes no elevation flag): apps whose
        recorded last outcome was Needs-administrator are flagged
        before anything installs. Returns the de-duplicated-to-run list
        (flagged apps removed if queued via the elevated helper).
        """
        if gui_functions.is_elevated():
            # Mirror-image trap: per-user packages cannot be updated from
            # an elevated context (winget rejects them).
            user_scope = [a for a in clean_updates
                          if str((self.config.app_history.get(a.get("id")) or {}).get("outcome", ""))
                          .startswith("Cannot update from administrator")]
            if user_scope:
                names = ", ".join(a["name"] for a in user_scope)
                self._log(f"<font color='orange'>Pre-flight: {names} are installed per-user and "
                          f"cannot be updated while elevated - they will likely fail here; "
                          f"run unelevated for those.</font>")
            return clean_updates
        flagged = [a for a in clean_updates
                   if str((self.config.app_history.get(a.get("id")) or {}).get("outcome", ""))
                   .startswith("Needs administrator")]
        if not flagged:
            return clean_updates
        names = ", ".join(a["name"] for a in flagged)
        self._log(f"<font color='orange'>Pre-flight: {names} needed administrator privileges "
                  f"last time.</font>")
        flagged_ids = {a.get("id") for a in flagged}
        if gui_functions.elevated_task_available():
            reply = gui_functions.question(
                self, "Administrator privileges needed",
                f"These updates needed administrator privileges last time:\n{names}\n\n"
                f"Queue them via the elevated helper task (no UAC prompt) and continue with the rest? "
                f"Choose No to run everything here anyway.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                if gui_functions.queue_elevated_upgrades([i for i in flagged_ids if i]):
                    self._log("<font color='#9db8bd'>Queued via elevated helper.</font>")
                    return [a for a in clean_updates if a.get("id") not in flagged_ids]
                self._log("<font color='orange'>Could not queue via elevated helper; continuing here.</font>")
            return clean_updates
        reply = gui_functions.question(
            self, "Administrator privileges needed",
            f"These updates needed administrator privileges last time:\n{names}\n\n"
            f"Relaunch Software Updater as administrator now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes and gui_functions.relaunch_as_admin():
            self.save_ui_state()
            QApplication.quit()
            return []
        return clean_updates

    def start_update(self, apps_to_update, confirm=False):
        """Starts the update process for the given app list."""
        # Ensure no malformed entries are sent to the function (checked
        # before hiding buttons; previously an empty list left the UI
        # stuck with only the Stop button visible).
        clean_updates = [app for app in apps_to_update if isinstance(app, dict) and "name" in app and "id" in app]
        pinned = [a for a in clean_updates if a.get("pinned")]
        if pinned:
            clean_updates = [a for a in clean_updates if not a.get("pinned")]
            self._log(f"<font color='#9db8bd'>{len(pinned)} pinned app(s) excluded from this run "
                      f"(unpin via double-click details).</font>")
        if not clean_updates:
            self._log("<font color='red'>No valid apps to update.</font>")
            return
        clean_updates = self._preflight_elevation(clean_updates)
        if not clean_updates:
            self._log("<font color='#9db8bd'>Nothing left to update here (handled by elevation flow).</font>")
            return
        if confirm and self.config.confirm_before_update_all:
            reply = gui_functions.question(
                self, "Update All Apps",
                f"Update all {len(clean_updates)} app(s)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        # Reset GUI progress widgets
        self.status_box.clear()
        self.progress_bar.setValue(0)
        self._strip_clear()

        # Remove update buttons, show stop button
        self.start_btn.hide()
        self.selected_btn.hide()
        self.stop_btn.show()
        self.updating = True
        self.last_attempted = list(clean_updates)
        self.last_outcomes = {}

        # Setup variables and signals for the QThread
        self.manager = UpdateManager(concurrent_limit=1 if self.config.sequential_updates else self.config.concurrent_updates,
                                     silent=self.config.silent_install,
                                     accept_agreements=self.config.accept_agreements,
                                     timeout_minutes=int(self.config.update_timeout_minutes or 0),
                                     retry_other_scope=self.config.retry_other_scope)
        self.manager.stop_requested = False
        self.manager.update_progress.connect(self.update_status)
        self.manager.app_progress.connect(self._on_app_progress)
        self.manager.update_app_being_processed.connect(
            lambda name: self._log(f"<b>Processing:</b> {name}")
        )
        self.manager.completed.connect(self.on_update_complete)

        # Call the update function in the new thread
        async_worker = AsyncWorker(self.manager.check_and_install, clean_updates)
        async_worker.signals.error.connect(self.show_error_message)
        self.threadpool.start(async_worker)

    def _rebuild_list(self, view_key, apps, with_versions):
        widget = self.view_widgets[view_key].findChild(QListWidget)
        widget.blockSignals(True)
        widget.clear()
        for app in apps:
            name = app.get("name", "Unknown")
            if view_key == "updates":
                text = f"{name} - {app.get('version', 'Unknown')} -> {app.get('available', 'Unknown')}"
            elif with_versions:
                text = f"{name} - {app.get('version', 'Unknown')}"
            else:
                text = name
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, app)
            if view_key in ("updates", "installed") and app.get("id") in self._app_status:
                kind = self._app_status[app["id"]]
                item.setIcon(_status_icon(kind))
                item.setToolTip(f"Status: {kind}")
            if app.get("pinned"):
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                font = item.font(); font.setItalic(True); item.setFont(font)
                item.setForeground(QColor("#888888"))
                item.setToolTip("Pinned in winget - double-click for details / unpin")
                if app.get("id") not in self._app_status:
                    item.setIcon(_status_icon("blocked"))
            if view_key == "updates" and not app.get("pinned"):
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
            if app.get("source", "") == "":
                font = item.font(); font.setItalic(True); item.setFont(font)
                if view_key == "installed":
                    item.setBackground(QColor("#4e1e1e"))
                    item.setHidden(not self.config.show_unsupported)
            widget.addItem(item)
        widget.sortItems(Qt.SortOrder.AscendingOrder)
        widget.blockSignals(False)
        self._apply_filter(getattr(self, "_filter_text", ""))
        return widget

    def on_update_complete(self):
        """Re-query winget, refresh both lists, and verify the result.

        Apps that were just "updated" but are still reported as having
        an update (stub/framework packages such as WindowsAppRuntime,
        where the installer succeeds but the registered version does
        not change) are now called out in the log instead of silently
        reappearing as if nothing happened.
        """
        self.updating = False
        self._strip_clear()
        self._pending_verify = []
        attempted = self.last_attempted
        # Remember per-app outcomes (drives the pre-flight elevation warning)
        for a in attempted:
            outcome = self.last_outcomes.get(a.get("name", ""))
            if outcome and a.get("id"):
                self.config.app_history[a["id"]] = {
                    "outcome": outcome, "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        if attempted:
            save_config(self.config)
        gui_functions.invalidate_caches()
        self.apps_list = gui_functions.get_installed_apps()
        self.updates_list = gui_functions.get_upgrade_list(self.apps_list, self.exclusions_list)

        keep_checked = self._checked_update_ids()
        self._rebuild_list("updates", self.updates_list, with_versions=True)
        self._restore_checked(keep_checked)
        self._rebuild_list("installed", self.apps_list, with_versions=True)  # was left stale

        needs_admin_apps: list[str] = []
        needs_admin_ids: list[str] = []
        no_applicable_apps: list[str] = []
        if self.config.verify_after_update and attempted:
            still = {a.get("id") for a in self.updates_list}
            verified = unverified = failed = needs_admin = no_applicable = 0
            for app in attempted:
                outcome = self.last_outcomes.get(app["name"], "")
                if app.get("id") in still:
                    now = next((u for u in self.updates_list if u.get("id") == app.get("id")), {})
                    rng = f"({now.get('version', '?')} -> {now.get('available', '?')})"
                    if outcome.startswith("Installer reported success"):
                        # e.g. OneDrive/Office: installer exited 0 but
                        # winget observed no version (ARP) change.
                        unverified += 1
                        self._set_app_status(app.get("id"), "unverified")
                        self._pending_verify.append(
                            {"name": app["name"], "id": app.get("id"), "version": app.get("version")})
                        self._log(
                            f"<font color='orange'><b>Not verified:</b> {app['name']} {rng} - installer succeeded "
                            f"but version unchanged (staged/channel-managed). Re-checking in 90s.</font>")
                        if app.get("id") == "Microsoft.Office":
                            guidance = gui_functions.office_channel_info()
                            if guidance:
                                self._log(f"<font color='#9db8bd'>{guidance}</font>")
                        elif app.get("id") == "Microsoft.OneDrive" and gui_functions.onedrive_running():
                            self._log("<font color='#9db8bd'>OneDrive is running - its installer stages "
                                      "the update until OneDrive closes or restarts.</font>")
                    elif outcome.startswith("Successfully updated"):
                        # Passed the immediate check but the final re-check lists it again.
                        unverified += 1
                        self._pending_verify.append(
                            {"name": app["name"], "id": app.get("id"), "version": app.get("version")})
                        self._log(
                            f"<font color='orange'><b>Not verified:</b> {app['name']} {rng} - passed the "
                            f"immediate check, but the final re-check still lists it. Re-checking in 90s.</font>")
                    elif outcome.startswith("Already up to date"):
                        unverified += 1
                        self._log(
                            f"<font color='orange'><b>Not verified:</b> {app['name']} {rng} - winget said "
                            f"already up to date, yet still lists an update.</font>")
                    elif outcome.startswith("Needs administrator"):
                        needs_admin += 1
                        self._set_app_status(app.get("id"), "admin")
                        needs_admin_apps.append(app["name"])
                        needs_admin_ids.append(app.get("id", ""))
                        self._log(
                            f"<font color='orange'><b>Needs administrator:</b> {app['name']} {rng} - "
                            f"run the app as administrator and retry.</font>")
                    elif outcome.startswith("No applicable upgrade"):
                        no_applicable += 1
                        self._set_app_status(app.get("id"), "blocked")
                        no_applicable_apps.append((app["id"], app.get("version")))
                        self._log(
                            f"<font color='yellow'><b>No applicable upgrade:</b> {app['name']} {rng} - "
                            f"newer version does not apply to this system. Skip it.</font>")
                    elif outcome.startswith("Installed (restart"):
                        unverified += 1
                        self._pending_verify.append(
                            {"name": app["name"], "id": app.get("id"), "version": app.get("version")})
                        self._log(
                            f"<font color='orange'><b>Restart required:</b> {app['name']} {rng} - installed, "
                            f"but a reboot is needed before winget sees the new version.</font>")
                    elif outcome.startswith("Timed out"):
                        failed += 1
                        self._log(
                            f"<font color='red'><b>Timed out:</b> {app['name']} {rng} - stopped after "
                            f"{self.config.update_timeout_minutes} min (configurable in Settings).</font>")
                    elif outcome.startswith("Installation cancelled"):
                        failed += 1
                        self._log(
                            f"<font color='orange'><b>Cancelled:</b> {app['name']} {rng} - the installer "
                            f"was cancelled (an elevation/install prompt may have been dismissed).</font>")
                    elif outcome.startswith("Cannot update from administrator"):
                        failed += 1
                        self._set_app_status(app.get("id"), "admin")
                        self._log(
                            f"<font color='orange'><b>Wrong context:</b> {app['name']} {rng} - installed "
                            f"per-user; winget can't update user-scope packages while elevated. "
                            f"Run Software Updater unelevated for this app.</font>")
                    elif outcome.startswith("Install technology changed"):
                        failed += 1
                        self._set_app_status(app.get("id"), "blocked")
                        self._log(
                            f"<font color='yellow'><b>Install technology changed:</b> {app['name']} {rng} - "
                            f"winget can't upgrade in place. Uninstall the old version "
                            f"(Settings > Apps), then install the new one.</font>")
                    else:
                        failed += 1
                        self._set_app_status(app.get("id"), "failed")
                        self._log(
                            f"<font color='red'><b>Could not be updated:</b> {app['name']} {rng} - "
                            f"still shows as updatable. See app.log / double-click for details.</font>")
                else:
                    verified += 1
                    self._set_app_status(app.get("id"), "verified")
                    if not outcome.startswith("Successfully updated"):
                        # Immediate-verified apps already got their green line per-app.
                        self._log(
                            f"<font color='green'><b>Successfully updated &amp; verified:</b> {app['name']}</font>")
            self._log(
                f"<b>Done:</b> {verified} verified, {unverified} installer-success-but-unverified, "
                f"{needs_admin} needing administrator, {no_applicable} no-applicable-upgrade, "
                f"{failed} failed.")
            if self._pending_verify:
                # Staged installs (Office Click-to-Run, OneDrive while
                # running) may only register after a delay: re-check soon
                # instead of declaring them stuck right away.
                self._log(
                    "<font color='#9db8bd'>Re-checking unverified installs in 90 seconds "
                    "(some installers stage updates asynchronously)…</font>")
                QTimer.singleShot(90_000, self._recheck_pending)

        # Offer to pin no-applicable packages in winget itself, so it
        # stops offering their inapplicable "updates" everywhere.
        if no_applicable_apps:
            self._offer_pinning(no_applicable_apps,
                                "have no applicable upgrade for this system")

        # Offer an elevated relaunch when elevation was the blocker and
        # we are not already elevated (one prompt, only when needed).
        if not needs_admin_apps:
            needs_admin_apps = [n for n, o in self.last_outcomes.items()
                                if o.startswith("Needs administrator")]
        if needs_admin_apps and not gui_functions.is_elevated() \
                and gui_functions.elevated_task_available() \
                and gui_functions.queue_elevated_upgrades([i for i in needs_admin_ids if i]):
            self._log(
                "<font color='#9db8bd'>Queued privileged updates via the elevated helper task "
                "(no UAC prompt). Results will appear in elevated-result.log; "
                "refresh in a moment or check again later.</font>")
            needs_admin_apps = []
        if needs_admin_apps and not gui_functions.is_elevated():
            reply = gui_functions.question(
                self, "Administrator privileges required",
                f"{len(needs_admin_apps)} update(s) need administrator privileges:\n"
                + "\n".join(needs_admin_apps)
                + "\n\nRelaunch Software Updater as administrator now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes and gui_functions.relaunch_as_admin():
                self.save_ui_state()
                QApplication.quit()
                return

        # Return update buttons, remove stop button
        self.start_btn.show()
        self.selected_btn.show()
        self.stop_btn.hide()
        self.update_button_states()

    def update_selected_apps(self):
        """Updates all apps marked with the checkmark box."""
        list_widget = self.view_widgets["updates"].findChild(QListWidget)
        selected_apps = []

        # Parse all entries in the update list, add checked entries to a new list
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                app = item.data(Qt.ItemDataRole.UserRole)
                if app:
                    selected_apps.append(app)

        self.start_update(apps_to_update=selected_apps)

    def stop_updates(self):
        """Stops the ongoing update process and kills running winget processes."""
        if self.manager:
            self.manager.request_stop()
            self._log("<font color='orange'>Update process has been requested to stop...</font>")

    def open_settings_dialog(self):
        """Settings dialog. Every change is saved to config.json immediately
        (previously the concurrency choice lived only in memory)."""
        dialog = QDialog(self)
        dialog.setObjectName("SettingsDialog")
        dialog.setWindowTitle("Settings")
        dialog.setModal(True)
        dialog.setWindowIcon(QIcon(gui_functions.resource_path("icon.ico")))
        dialog.setMinimumWidth(500)

        def _spin(lo, hi, val):
            s = _SpinBox(); s.setObjectName("SettingsComboBox"); s.setRange(lo, hi)
            s.setFixedWidth(64); s.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            s.setValue(int(val)); return s

        def _check(text, attr, on_change=None):
            box = QCheckBox(text)
            box.setObjectName("SettingsLabel")
            box.setChecked(bool(getattr(self.config, attr)))
            box.toggled.connect(lambda c, a=attr, cb=on_change: self._config_changed(a, c, cb))
            return box

        def _form_group(title, rows):
            """rows: list of (label, widget) for spin rows, or QCheckBox."""
            group = QGroupBox(title)
            group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            lay = QFormLayout(group)
            lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
            for row in rows:
                if isinstance(row, tuple):
                    lay.addRow(QLabel(row[0], objectName="SettingsLabel"), row[1])
                else:
                    lay.addRow(row)
            return group

        spin = _spin(1, 10, self.config.concurrent_updates)
        spin.valueChanged.connect(self.handle_concurrency_change)
        timeout_spin = _spin(0, 180, self.config.update_timeout_minutes or 0)
        timeout_spin.valueChanged.connect(
            lambda v: self._config_changed("update_timeout_minutes", int(v)))

        updates_group = _form_group("Updates", [
            ("Apps updated at once:", spin),
            ("Per-app timeout (min, 0 = off):", timeout_spin),
            _check("Verify updates after installing (re-check with winget)", "verify_after_update"),
            _check("Install silently (--silent)", "silent_install"),
            _check("Accept source/package agreements automatically", "accept_agreements"),
            _check("Update one app at a time (no stacked UAC prompts; slower)", "sequential_updates"),
            _check("Retry with user scope if version unchanged after install", "retry_other_scope"),
            _check("Confirm before \"Update All Apps\"", "confirm_before_update_all"),
        ])

        font_spin = _spin(8, 16, self.config.ui_font_size or 10)
        font_spin.valueChanged.connect(
            lambda v: (self._config_changed("ui_font_size", int(v)), self._apply_font_size()))
        bg_spin = _spin(0, 168, self.config.background_check_hours or 0)
        bg_spin.valueChanged.connect(
            lambda v: (self._config_changed("background_check_hours", int(v)),
                       self._apply_background_timer()))
        interface_group = _form_group("Interface && background", [
            ("UI font size:", font_spin),
            ("Background check every (hours, 0 = off):", bg_spin),
            _check("Show apps that can't be auto-updated in Installed Apps", "show_unsupported",
                   lambda: self._rebuild_list("installed", self.apps_list, with_versions=True)),
            _check("High contrast text", "high_contrast",
                   lambda: self._apply_high_contrast(self.config.high_contrast)),
            _check("Check for Software Updater updates on startup", "check_for_app_updates"),
            _check("Minimize to system tray instead of closing", "minimize_to_tray",
                   lambda: self._apply_tray()),
            _check("Remind me about updates at Windows logon (app stays hidden in tray)",
                   "startup_reminder",
                   lambda: (self._apply_startup_reminder(), self._apply_tray())),
            _check("Show per-app progress while updating", "show_app_progress",
                   lambda: self._apply_app_progress_visibility()),
            _check("Confirm before closing while updates run", "confirm_close_while_updating"),
        ])

        support_group = QGroupBox("Data && support")
        support_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        support_lay = QVBoxLayout(support_group)
        bundle_row = QHBoxLayout()
        export_btn = QPushButton("Export config bundle…")
        export_btn.setToolTip(
            "Save a zip containing config.json, exclusions.json, the app.log "
            "tail, and your winget pins/sources, to a file you choose. "
            "Nothing is uploaded anywhere.")
        export_btn.clicked.connect(self._export_bundle)
        import_btn = QPushButton("Import config bundle…")
        import_btn.setToolTip(
            "Replace your current config.json and exclusions.json with the "
            "copies inside the chosen bundle zip, and re-apply the winget "
            "pins stored in it. Other files in the zip are ignored.")
        import_btn.clicked.connect(self._import_bundle)
        bundle_row.addWidget(export_btn); bundle_row.addWidget(import_btn)
        support_lay.addLayout(bundle_row)
        support_row = QHBoxLayout()
        diag_btn = QPushButton("Copy diagnostics")
        diag_btn.setToolTip(
            "Copy a diagnostics report to the clipboard: versions, elevation "
            "status, config directory, winget pins and sources, current "
            "settings, and the tail of app.log. Pastes anywhere; nothing is sent.")
        diag_btn.clicked.connect(self.copy_diagnostics)
        support_row.addWidget(diag_btn)
        repair_btn = QPushButton("Repair winget sources")
        repair_btn.setToolTip(
            "Run 'winget source update' to re-download the package indexes "
            "from all sources. Fixes stale or broken search results; does "
            "not install, update, or remove any app.")
        repair_btn.clicked.connect(self._repair_sources)
        support_row.addWidget(repair_btn)
        support_lay.addLayout(support_row)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(10)
        layout.addWidget(updates_group)
        layout.addWidget(interface_group)
        layout.addWidget(support_group)
        close_btn = QPushButton("Close")
        close_btn.setToolTip("Close settings. Every change above is already saved.")
        close_btn.setObjectName("SettingsCloseButton")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)
        gui_functions.darken_titlebar(dialog)
        dialog.exec()

    def _export_bundle(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export config bundle", "software-updater-bundle.zip", "Zip (*.zip)")
        if path:
            gui_functions.export_bundle(path)
            self._log("<font color='#9db8bd'>Config bundle exported.</font>")

    def _import_bundle(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import config bundle", "", "Zip (*.zip)")
        if not path:
            return
        try:
            restored = gui_functions.import_bundle(path)
        except Exception as e:  # noqa: BLE001 - surface any zip problem to the user
            QMessageBox.warning(self, "Import failed", f"Could not import bundle:\n{e}")
            return
        if restored:
            self.config = load_config()
            self.exclusions_list = gui_functions.load_exclusions()
            self._apply_font_size()
            self._log(
                f"<font color='#9db8bd'>Imported: {', '.join(restored)}. Refreshing lists…</font>")
            self.refresh_lists_background()

    def _config_changed(self, attr, value, on_change=None):
        setattr(self.config, attr, value)
        save_config(self.config)  # permanent: %LOCALAPPDATA%\Software Updater\config.json
        if on_change:
            on_change()

    def handle_concurrency_change(self, value):
        """Persist concurrency; warn once (persistently) about very high values."""
        self._config_changed("concurrent_updates", int(value))
        if value >= 5 and not self.config.warned_high_concurrency:
            gui_functions.show_warning("Running more than 5 concurrent updates may slow down your system.")
            self.config.warned_high_concurrency = True
            save_config(self.config)

    def save_ui_state(self):
        """Remember splitter position, last tab and config (in config.json). Idempotent."""
        self.config.ui_splitter_state = bytes(self.splitter.saveState().toBase64()).decode()
        self.config.last_tab = self.stack.currentIndex()
        save_config(self.config)

    # --- per-app progress strip -------------------------------------------------
    _STRIP_MAX_ROWS = 4

    def _strip_app_name(self, app_id):
        for a in list(getattr(self, "last_attempted", [])) + self.updates_list + self.apps_list:
            if a.get("id") == app_id:
                return a.get("name", app_id)
        return app_id

    def _on_app_progress(self, app_id, phase):
        """Create/update the strip row for one in-flight app."""
        if not app_id or not getattr(self.config, "show_app_progress", True):
            return
        row = self._strip_rows.get(app_id)
        if row is None:
            widget = QWidget()
            lay = QHBoxLayout(widget)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            name_lbl = QLabel(self._strip_app_name(app_id))
            name_lbl.setObjectName("StripNameLabel")
            name_lbl.setFixedWidth(150)
            mid = QWidget()
            mid_lay = QVBoxLayout(mid)
            mid_lay.setContentsMargins(0, 0, 0, 0)
            mid_lay.setSpacing(2)
            phase_lbl = QLabel(phase)
            phase_lbl.setObjectName("StripPhaseLabel")
            bar = QProgressBar()
            bar.setObjectName("AppProgressBar")
            bar.setRange(0, 0)  # busy/indeterminate: spike proved no % exists
            bar.setFixedHeight(5)
            bar.setTextVisible(False)
            mid_lay.addWidget(phase_lbl)
            mid_lay.addWidget(bar)
            time_lbl = QLabel("0:00")
            time_lbl.setObjectName("StripTimeLabel")
            lay.addWidget(name_lbl)
            lay.addWidget(mid, 1)
            lay.addWidget(time_lbl)
            self.progress_strip.layout().insertWidget(
                self.progress_strip.layout().count() - 1, widget)
            row = {"widget": widget, "phase": phase_lbl, "bar": bar,
                   "time": time_lbl, "started": time.monotonic()}
            self._strip_rows[app_id] = row
        if phase and phase != "unknown":
            row["phase"].setText(phase)
            row["phase"].setProperty("phase", "installing" if phase == "installing" else "")
            row["phase"].style().unpolish(row["phase"]); row["phase"].style().polish(row["phase"])
            row["bar"].setProperty("phase", "installing" if phase == "installing" else "")
            row["bar"].style().unpolish(row["bar"]); row["bar"].style().polish(row["bar"])
        self._strip_relayout()

    def _strip_finish(self, app_id):
        row = self._strip_rows.pop(app_id, None)
        if row is not None:
            row["widget"].deleteLater()
            self._strip_relayout()

    def _strip_clear(self):
        for app_id in list(self._strip_rows):
            self._strip_finish(app_id)

    def _strip_relayout(self):
        visible = bool(self._strip_rows) and getattr(self.config, "show_app_progress", True)
        self.progress_strip.setVisible(visible)
        if not self._strip_timer.isActive() and visible:
            self._strip_timer.start(1000)
        elif not visible:
            self._strip_timer.stop()
        overflow = 0
        for i, row in enumerate(self._strip_rows.values()):
            shown = i < self._STRIP_MAX_ROWS
            row["widget"].setVisible(shown)
            if not shown:
                overflow += 1
        self._strip_more_label.setText(f"+{overflow} more updating…" if overflow else "")
        self._strip_more_label.setVisible(overflow > 0)

    def _strip_tick(self):
        for row in self._strip_rows.values():
            secs = int(time.monotonic() - row["started"])
            row["time"].setText(f"{secs // 60}:{secs % 60:02d}")

    def _apply_app_progress_visibility(self):
        if not getattr(self.config, "show_app_progress", True):
            self._strip_clear()
        else:
            self._strip_relayout()

    def update_status(self, progress, message):
        """Prints the update status of apps in the update process to the status box."""
        self.progress_bar.setValue(progress)
        # Record "<status>: <app name>" for post-update verification.
        if ": " in message:
            status, app_name = message.split(": ", 1)
            self.last_outcomes[app_name.strip()] = status
            kind = ("verified" if status.startswith("Successfully updated")
                    else "pending" if status.startswith("Installer reported")
                    else "admin" if status.startswith(("Needs administrator", "Cannot update from administrator"))
                    else "blocked" if status.startswith(("No applicable", "Install technology changed"))
                    else "restart" if status.startswith("Installed (restart")
                    else "failed" if status.startswith(("Could not", "Timed out", "Installation cancelled"))
                    else None)
            app_id = next((a.get("id") for a in self.last_attempted
                           if a.get("name") == app_name.strip()), None)
            if app_id:
                self._strip_finish(app_id)
            if kind:
                self._set_app_status(app_id, kind)
        if "All updates completed" in message:
            # Don't declare completion yet - verification verdicts follow.
            self._log("<font color='#9db8bd'>Installers finished - verifying with winget...</font>")
        elif "Installer reported success" in message:
            # Interim only - final verdict comes from the winget re-check.
            self._log(f"<font color='#9db8bd'>{message}</font>")
        elif "Successfully updated" in message:
            self._log(f"<font color='green'>{message}</font>")
        elif "Already up to date" in message:
            # Previously misreported as a green "Successfully updated",
            # which is why apps appeared to update yet stayed listed.
            self._log(f"<font color='yellow'>{message}</font>")
        elif "Could not be updated" in message:
            self._log(f"<font color='red'>{message}</font>")
        elif "Needs administrator" in message or "Installation cancelled" in message \
                or "Timed out" in message or "Installed (restart" in message \
                or "Cannot update from administrator" in message:
            self._log(f"<font color='orange'>{message}</font>")
        elif "No applicable upgrade" in message or "Install technology changed" in message:
            self._log(f"<font color='yellow'>{message}</font>")
        else:
            self._log(message)

    def show_error_message(self, message):
        """Prints an error message in the status text box."""
        self._log(f"<font color='red'>Error: {message}</font>")

    def closeEvent(self, event):
        """Confirms (if configured) and stops updates before exit, then persists UI state.

        Uses self.updating rather than `self.manager`: manager stayed
        non-None forever after the first run, so every later close
        wrongly prompted "updates are still running".
        """
        if self.updating and self.config.confirm_close_while_updating:
            reply = gui_functions.question(
                self,
                "Confirm Exit",
                "Updates are still running. Are you sure you want to exit?\n The currently running updates will still finish.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.stop_updates()
        self.save_ui_state()
        event.accept()


def setup_logging():
    """Log to <config_dir>\\app.log (rotating) + console.

    The windowed .exe has no console, so updater warnings previously
    vanished in production builds.
    """
    from logging.handlers import RotatingFileHandler
    log_dir = gui_functions.config_dir()
    import os
    os.makedirs(log_dir, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_h = RotatingFileHandler(os.path.join(log_dir, "app.log"),
                                 maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_h.setFormatter(fmt)
    stream_h = logging.StreamHandler()
    stream_h.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(file_h)
    root.addHandler(stream_h)
    root.setLevel(logging.INFO)


if __name__ == "__main__":
    # Give the process its own taskbar identity so Windows 11 shows the
    # .exe cogwheel icon instead of the generic Python icon. The visible
    # (frameless) top-level window also needs the icon set on it, not
    # only on the child content widget - that was the missing-logo bug.
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ArsenijevicDev.SoftwareUpdater.2.1")
    except Exception:
        pass

    setup_logging()

    # Elevated-helper / one-shot CLI modes (no GUI): used by the
    # optional highest-privileges scheduled task.
    if "--upgrade-one" in sys.argv:
        idx = sys.argv.index("--upgrade-one")
        app_id = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        r = subprocess.run(gui_functions.winget_cmd(
            "upgrade", "--id", app_id, "-e", "--silent",
            "--accept-source-agreements", "--accept-package-agreements",
            "--disable-interactivity"))
        sys.exit(r.returncode)
    if "--elevated-runner" in sys.argv:
        import json as _json
        queue = os.path.join(gui_functions.config_dir(), gui_functions.ELEVATED_QUEUE)
        try:
            ids = _json.loads(open(queue, encoding="utf-8").read())
        except Exception:
            ids = []
        results = []
        for app_id in ids:
            r = subprocess.run(gui_functions.winget_cmd(
                "upgrade", "--id", app_id, "-e", "--silent",
                "--accept-source-agreements", "--accept-package-agreements",
                "--disable-interactivity"),
                capture_output=True, text=True)
            results.append(f"{app_id}: rc={r.returncode}")
            logging.info("elevated upgrade %s rc=%s", app_id, r.returncode)
        with open(os.path.join(gui_functions.config_dir(), "elevated-result.log"), "a", encoding="utf-8") as f:
            f.write("\n".join(str(x) for x in results) + "\n")
        try:
            os.remove(queue)
        except OSError:
            pass
        sys.exit(0)

    # Logon-reminder mode: hidden resident tray process. A named mutex
    # keeps a second trigger (or a manual launch) from stacking copies.
    start_in_tray = "--start-in-tray" in sys.argv
    _instance_mutex = None
    if start_in_tray:
        try:
            import ctypes
            _instance_mutex = ctypes.windll.kernel32.CreateMutexW(
                None, False, "ArsenijevicDev.SoftwareUpdater.Reminder")
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                sys.exit(0)
        except Exception:
            _instance_mutex = None  # guard is best-effort; never block startup

    application = QApplication(
        [sys.argv[0]] + [a for a in sys.argv[1:] if a != "--start-in-tray"])
    application.setApplicationName("Software Updater")
    application.setOrganizationName("Arsenijevic Dev")
    app_icon = QIcon(gui_functions.resource_path("icon.ico"))
    application.setWindowIcon(app_icon)
    # No first-run downloads: use a bundled/system winget if present,
    # otherwise explain (with a link) and exit. The WinGet PowerShell
    # module is no longer needed or installed.
    gui_functions.require_winget()

    main_widget = MainWindow()
    from frameless_window import FramelessWindow
    window = FramelessWindow(main_widget)

    window.setWindowIcon(app_icon)
    application.aboutToQuit.connect(main_widget.save_ui_state)
    application.aboutToQuit.connect(window.save_geometry)

    # System tray: created/removed live by _apply_tray() as config toggles.
    main_widget._start_in_tray = start_in_tray
    main_widget.attach_tray_window(window)
    main_widget._apply_tray()

    if not start_in_tray:
        window.show()
    # else: stay hidden in the tray; the startup refresh notifies if
    # updates exist (see _apply_refreshed_lists).

    sys.exit(application.exec())
