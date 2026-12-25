import json
import time

import pytest
from PyQt6.QtCore import Qt, QPoint, QPointF
from PyQt6.QtGui import QMouseEvent, QGuiApplication
from PyQt6.QtWidgets import QApplication, QListWidget, QMessageBox, QSpinBox, QDialog

import gui_functions as gf
from gui import MainWindow, ToggleDeselectListWidget
from frameless_window import FramelessWindow

APPS = [
    {"name": "7-Zip", "id": "7zip.7zip", "version": "25.01", "available": "26.06", "source": "winget"},
    {"name": "Viber", "id": "Rakuten.Viber", "version": "28.2.0.0", "available": "29.9.2.0", "source": "winget"},
    {"name": "Legacy Tool", "id": "Legacy.Tool", "version": "1.0", "available": "", "source": ""},
]
UPDATES = [a for a in APPS if a["available"]]


@pytest.fixture
def canned(monkeypatch):
    gf._PINNED_CACHE = set()
    monkeypatch.setattr(gf, "get_installed_apps", lambda force=False: list(APPS))
    monkeypatch.setattr(gf, "get_upgrade_list", lambda apps, excl, pinned_ids=None, force=False: list(UPDATES))
    monkeypatch.setattr(gf, "get_pinned_ids", lambda: set())
    return gf


def make_window(canned):
    mw = MainWindow()
    win = FramelessWindow(mw)
    win.show()
    app = QApplication.instance()
    for _ in range(100):
        app.processEvents()
        if mw.apps_list:
            break
        time.sleep(0.05)
    app.processEvents()
    return mw, win


def send_mouse(win, kind, gpos, buttons=Qt.MouseButton.NoButton, btn=Qt.MouseButton.NoButton):
    app = QApplication.instance()
    target = app.widgetAt(gpos) or win
    local = target.mapFromGlobal(gpos)
    t = {"p": QMouseEvent.Type.MouseButtonPress, "m": QMouseEvent.Type.MouseMove,
         "r": QMouseEvent.Type.MouseButtonRelease}[kind]
    app.sendEvent(target, QMouseEvent(t, QPointF(local), QPointF(gpos), btn, buttons,
                                      Qt.KeyboardModifier.NoModifier))
    app.processEvents()


def test_async_startup_populates(canned):
    mw, win = make_window(canned)
    assert len(mw.apps_list) == 3
    assert len(mw.updates_list) == 2
    assert "Found 3 installed apps" in mw.status_box.toPlainText()
    win.close()


def test_tabs_and_last_tab_persisted(canned, tmp_path):
    mw, win = make_window(canned)
    nav = list(mw.nav_buttons.values())
    mw.switch_view(2, nav[2])
    assert mw.stack.currentIndex() == 2
    mw.save_ui_state()
    data = json.load(open(tmp_path / "config.json"))
    assert data["last_tab"] == 2
    assert data["ui_splitter_state"]
    win.close()


def test_filter_hides_nonmatching(canned):
    mw, win = make_window(canned)
    mw.filter_edit.setText("7-zip")
    widget = mw.view_widgets["installed"].findChild(QListWidget)
    visible = [widget.item(i).text() for i in range(widget.count()) if not widget.item(i).isHidden()]
    assert len(visible) == 1 and "7-Zip" in visible[0]
    mw.filter_edit.clear()
    visible = [widget.item(i).text() for i in range(widget.count()) if not widget.item(i).isHidden()]
    assert len(visible) == 3
    win.close()


def test_skip_and_restore_app(canned, tmp_path):
    mw, win = make_window(canned)
    installed = mw.view_widgets["installed"].findChild(QListWidget)
    mw.switch_view(2, list(mw.nav_buttons.values())[2])
    target = next(installed.item(i) for i in range(installed.count())
                  if "Viber" in installed.item(i).text())
    installed.setCurrentItem(target)
    mw.update_button_states()
    mw.exclude_app()
    assert (tmp_path / "exclusions.json").exists()
    saved = json.load(open(tmp_path / "exclusions.json"))
    assert any(a.get("name") == "Viber" for a in saved)
    # restore it back
    excluded = mw.view_widgets["excluded"].findChild(QListWidget)
    assert excluded.count() == 1
    excluded.setCurrentItem(excluded.item(0))
    mw.include_app()
    assert excluded.count() == 0
    win.close()


def test_toggle_deselect_widget():
    app = QApplication.instance()
    w = ToggleDeselectListWidget()
    from PyQt6.QtWidgets import QListWidgetItem
    it = QListWidgetItem("Foo")
    w.addItem(it)
    w.resize(300, 100)
    w.show()
    app.processEvents()

    def press(pos):
        w.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(pos),
                                      Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                      Qt.KeyboardModifier.NoModifier))
        app.processEvents()

    rect = w.visualItemRect(it)
    press(rect.center())
    assert w.selectedItems()
    # Fast second press (<250ms) = double-click pending: selection kept,
    # and the double-click event is not suppressed.
    press(rect.center())
    assert w.selectedItems()
    dbl = []
    w.itemDoubleClicked.connect(lambda i: dbl.append(i))
    w.mouseDoubleClickEvent(QMouseEvent(QMouseEvent.Type.MouseButtonDblClick,
                                        QPointF(rect.center()), Qt.MouseButton.LeftButton,
                                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    assert dbl == [it]
    # Slow second press (>250ms) deselects.
    time.sleep(0.3)
    press(rect.center())
    assert not w.selectedItems() and w.currentItem() is None
    w.close()


def test_update_status_records_outcomes(canned):
    mw, win = make_window(canned)
    mw.update_status(50, "Installer reported success: Viber")
    assert mw.last_outcomes["Viber"].startswith("Installer reported success")
    mw.update_status(100, "Needs administrator privileges: ChatGPT")
    assert mw.last_outcomes["ChatGPT"].startswith("Needs administrator")
    mw.update_status(100, "Successfully updated: App")
    assert mw.last_outcomes["App"] == "Successfully updated"
    win.close()


def test_verification_branches(canned, monkeypatch):
    monkeypatch.setattr(gf, "question",
                        lambda *a, **k: QMessageBox.StandardButton.No)
    mw, win = make_window(canned)
    still = {"name": "Microsoft OneDrive", "id": "Microsoft.OneDrive",
             "version": "26.139", "available": "26.218", "source": "winget"}
    gone = {"name": "7-Zip", "id": "7zip.7zip", "version": "26.06", "available": "", "source": "winget"}
    gf.get_installed_apps = lambda: [still, gone]
    gf.get_upgrade_list = lambda a, e, pinned_ids=None: [still]
    mw.last_attempted = [
        {"name": "Microsoft OneDrive", "id": "Microsoft.OneDrive"},
        {"name": "7-Zip", "id": "7zip.7zip"},
        {"name": "ChatGPT", "id": "OpenAI.ChatGPT"},
        {"name": "Viber", "id": "Rakuten.Viber"},
    ]
    gf.get_upgrade_list = lambda a, e, pinned_ids=None: [
        still,
        {"name": "ChatGPT", "id": "OpenAI.ChatGPT", "version": "1", "available": "2", "source": "winget"},
        {"name": "Viber", "id": "Rakuten.Viber", "version": "28", "available": "29", "source": "winget"},
    ]
    mw.last_outcomes = {
        "Microsoft OneDrive": "Installer reported success",
        "7-Zip": "Installer reported success",
        "ChatGPT": "Needs administrator privileges",
        "Viber": "No applicable upgrade found for this system",
    }
    mw.status_box.clear()
    mw.on_update_complete()
    txt = mw.status_box.toPlainText()
    assert "Not verified" in txt and "Microsoft OneDrive" in txt
    assert "Successfully updated & verified: 7-Zip" in txt
    assert "Needs administrator: ChatGPT" in txt
    assert "No applicable upgrade: Viber" in txt
    assert "1 verified, 1 installer-success-but-unverified, 1 needing administrator, 1 no-applicable-upgrade, 0 failed" in txt
    win.close()


def test_verification_wrong_context_and_tech_changed(canned, monkeypatch):
    monkeypatch.setattr(gf, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    mw, win = make_window(canned)
    runtime = {"name": "WindowsAppRuntime.2", "id": "Microsoft.WindowsAppRuntime.2",
               "version": "2.6", "available": "2.7", "source": "winget"}
    audacity = {"name": "Audacity", "id": "Audacity.Audacity",
                "version": "3.7.9", "available": "4.0", "source": "winget"}
    gf.get_installed_apps = lambda: [runtime, audacity]
    gf.get_upgrade_list = lambda a, e, pinned_ids=None: [runtime, audacity]
    mw.last_attempted = [
        {"name": "WindowsAppRuntime.2", "id": "Microsoft.WindowsAppRuntime.2"},
        {"name": "Audacity", "id": "Audacity.Audacity"},
    ]
    mw.last_outcomes = {
        "WindowsAppRuntime.2": "Cannot update from administrator context (user-scope package)",
        "Audacity": "Install technology changed (uninstall old version first)",
    }
    mw.status_box.clear()
    mw.on_update_complete()
    txt = mw.status_box.toPlainText()
    assert "Wrong context:" in txt and "unelevated" in txt
    assert "Install technology changed:" in txt and "Uninstall the old version" in txt
    win.close()


def test_delayed_recheck_verified_and_still(canned, monkeypatch):
    monkeypatch.setattr(gf, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    mw, win = make_window(canned)
    mw._pending_verify = [{"name": "OneDrive", "id": "Microsoft.OneDrive", "version": "1.0"}]
    mw._pending_recheck = True
    mw._apply_refreshed_lists(([{"name": "OneDrive", "id": "Microsoft.OneDrive", "version": "2.0",
                                  "available": "", "source": "winget"}], []))
    assert "Verified after delay" in mw.status_box.toPlainText()
    # still listed after re-check -> message + pin offer (declined via patched question)
    mw._pending_verify = [{"name": "OneDrive", "id": "Microsoft.OneDrive", "version": "1.0"}]
    mw._pending_recheck = True
    upd = {"name": "OneDrive", "id": "Microsoft.OneDrive", "version": "1.0",
           "available": "2.0", "source": "winget"}
    mw._apply_refreshed_lists(([upd], [upd]))
    assert "Still unverified:" in mw.status_box.toPlainText()
    win.close()


def test_settings_dialog_spinbox_fixed_width(canned, monkeypatch):
    mw, win = make_window(canned)
    captured = {}
    monkeypatch.setattr(QDialog, "exec", lambda self: captured.setdefault("d", self))
    mw.open_settings_dialog()
    spins = captured["d"].findChildren(QSpinBox)
    assert spins and all(s.width() == 64 for s in spins)
    from PyQt6.QtWidgets import QGroupBox, QTabWidget
    titles = [g.title() for g in captured["d"].findChildren(QGroupBox)]
    assert sorted(titles) == sorted(["Updates", "Interface && background", "Data && support"])
    assert captured["d"].findChild(QTabWidget) is None  # one-screen settings
    # changing concurrency persists immediately (find it by its initial value)
    conc = next(s for s in spins if s.value() == mw.config.concurrent_updates)
    conc.setValue(4)
    data = json.load(open(__import__("os").path.join(
        __import__("gui_functions").config_dir(), "config.json")))
    assert data["concurrent_updates"] == 4
    captured["d"].show(); QApplication.instance().processEvents()
    # Opening settings must not auto-select any spin value
    assert all(s.lineEdit().selectedText() == "" for s in spins)
    captured["d"].close()
    win.close()


def test_preflight_elevation_history(canned, monkeypatch):
    mw, win = make_window(canned)
    mw.config.app_history = {"OpenAI.ChatGPT": {"outcome": "Needs administrator privileges", "ts": "2026-01-01"}}
    monkeypatch.setattr(gf, "is_elevated", lambda: False)
    clean = [{"name": "ChatGPT", "id": "OpenAI.ChatGPT"}, {"name": "7-Zip", "id": "7zip.7zip"}]
    # No elevated task: prompt declined -> continue with everything
    monkeypatch.setattr(gf, "elevated_task_available", lambda: False)
    monkeypatch.setattr(gf, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert len(mw._preflight_elevation(clean)) == 2
    # Elevated task available + Yes -> flagged app queued and removed
    queued = {}
    monkeypatch.setattr(gf, "elevated_task_available", lambda: True)
    monkeypatch.setattr(gf, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(gf, "queue_elevated_upgrades", lambda ids: queued.setdefault("ids", ids) or True)
    out = mw._preflight_elevation(clean)
    assert [a["id"] for a in out] == ["7zip.7zip"]
    assert queued["ids"] == ["OpenAI.ChatGPT"]
    # No history -> no prompt at all (question would raise if called)
    mw.config.app_history = {}
    def boom(*a, **k):
        raise AssertionError("question should not be called")
    monkeypatch.setattr(gf, "question", boom)
    assert len(mw._preflight_elevation(clean)) == 2
    win.close()


def test_app_status_icon_applied(canned):
    mw, win = make_window(canned)
    mw._set_app_status("7zip.7zip", "verified")
    widget = mw.view_widgets["updates"].findChild(QListWidget)
    item = next(widget.item(i) for i in range(widget.count())
                if (widget.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("id") == "7zip.7zip")
    assert not item.icon().isNull()
    assert mw._app_status["7zip.7zip"] == "verified"
    win.close()


def test_pinned_app_visible_but_not_checkable(canned):
    mw, win = make_window(canned)
    pinned = {"name": "PinnedApp", "id": "Pinned.App", "version": "1.0",
              "available": "2.0", "source": "winget", "pinned": True}
    mw.updates_list = [pinned]
    widget = mw._rebuild_list("updates", [pinned], with_versions=True)
    item = widget.item(0)
    assert not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
    assert "Pinned" in item.toolTip()
    mw.update_button_states()
    assert not mw.start_btn.isEnabled()  # only pinned updates available
    win.close()


def test_loading_placeholder_and_log_timestamp(canned):
    import re
    mw, win = make_window(canned)
    mw._show_loading_placeholders()
    widget = mw.view_widgets["updates"].findChild(QListWidget)
    assert widget.count() == 1 and "Checking for updates" in widget.item(0).text()
    assert not (widget.item(0).flags() & Qt.ItemFlag.ItemIsEnabled)
    assert not mw.start_btn.isEnabled() or mw.updates_list  # data-driven enable
    mw._apply_refreshed_lists((list(APPS), list(UPDATES)))
    assert widget.count() == len(UPDATES)
    mw._log("hello-log")
    first = mw.status_box.toPlainText().splitlines()[-1]
    assert re.match(r"\d\d:\d\d:\d\d\s+hello-log", first)
    win.close()


def test_spinbox_click_selects_all():
    from gui import _SpinBox
    from PyQt6.QtCore import QPointF as _PF
    s = _SpinBox(); s.setRange(1, 99); s.setValue(10)
    s.resize(90, 22); s.show(); s.raise_(); s.activateWindow()
    app = QApplication.instance(); app.processEvents()
    le = s.lineEdit()
    le.setFocus(); app.processEvents()
    le.setCursorPosition(1)  # cursor between "1" and "0"
    # Real click lands on the inner line edit (child widget); focus +
    # deferred selectAll must then select the whole value.
    app.sendEvent(le, QMouseEvent(QMouseEvent.Type.MouseButtonPress, _PF(6, 8),
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                  Qt.KeyboardModifier.NoModifier))
    app.processEvents(); app.processEvents()
    assert le.selectedText() == "10"
    s.close()


def test_darken_titlebar_no_crash():
    import gui_functions as gf
    d = QDialog()
    gf.darken_titlebar(d)  # Windows/DWM call; must simply not raise
    d.close()


def test_app_stylesheet_applied(canned):
    mw, win = make_window(canned)
    ss = QApplication.instance().styleSheet()
    assert "QLineEdit" in ss and "QMessageBox" in ss and "QPlainTextEdit" in ss
    assert not hasattr(mw, "diag_btn")  # diagnostics moved into Settings
    win.close()


def test_frameless_resize_corners_and_hover(canned):
    mw, win = make_window(canned)
    win.setGeometry(0, 0, 600, 565)
    QApplication.instance().processEvents()
    corner = win.geometry().bottomRight() - QPoint(3, 3)
    send_mouse(win, "m", corner)
    oc = QGuiApplication.overrideCursor()
    assert oc is not None and oc.shape() == Qt.CursorShape.SizeFDiagCursor
    send_mouse(win, "m", win.geometry().center())
    assert QGuiApplication.overrideCursor() is None
    # corner drag resizes both axes
    send_mouse(win, "p", corner, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send_mouse(win, "m", corner + QPoint(60, 45), Qt.MouseButton.LeftButton)
    send_mouse(win, "r", corner + QPoint(60, 45))
    assert win.width() > 600 and win.height() > 565
    # center is not a resize zone
    assert win._resize_dir_at(win.mapToGlobal(win.rect().center())) is None
    win.close()


def test_frameless_geometry_roundtrip(canned, tmp_path):
    mw, win = make_window(canned)
    win.setGeometry(10, 20, 640, 480)
    win.save_geometry()
    data = json.load(open(tmp_path / "config.json"))
    assert data["ui_window_geometry"]
    win2 = FramelessWindow(MainWindow())
    assert (win2.width(), win2.height()) == (640, 480)
    win.close(); win2.close()


def test_close_to_tray_hides(canned):
    mw, win = make_window(canned)
    win.close_to_tray = True
    win.show()
    win.close()
    assert win.isHidden() and not win.force_quit
    win.force_quit = True
    win.close()
    # now actually closes (no error); restore for fixture teardown
    win.show()


def test_close_to_tray_follows_config_live(canned):
    mw, win = make_window(canned)
    mw.config.minimize_to_tray = True
    assert win.close_to_tray is True
    win.show()
    win.close()
    assert win.isHidden()
    mw.config.minimize_to_tray = False
    assert win.close_to_tray is False
    win.show()
    win.close()


def test_app_progress_strip_rows_cap_and_toggle(canned):
    mw, win = make_window(canned)
    mw.last_attempted = [{"id": f"A{i}.B", "name": f"App{i}"} for i in range(6)]
    for i in range(6):
        mw._on_app_progress(f"A{i}.B", "downloading")
    assert len(mw._strip_rows) == 6
    assert mw.progress_strip.isVisible()
    shown = [r for r in mw._strip_rows.values() if not r["widget"].isHidden()]
    assert len(shown) == 4
    assert mw._strip_more_label.text() == "+2 more updating…"
    # elapsed timer ticks from row start
    import time as _time
    mw._strip_rows["A0.B"]["started"] = _time.monotonic() - 65
    mw._strip_tick()
    assert mw._strip_rows["A0.B"]["time"].text() == "1:05"
    # phase change tints the bar via the dynamic property
    mw._on_app_progress("A0.B", "installing")
    assert mw._strip_rows["A0.B"]["phase"].text() == "installing"
    assert mw._strip_rows["A0.B"]["bar"].property("phase") == "installing"
    assert mw._strip_rows["A0.B"]["phase"].property("phase") == "installing"
    # labels carry objectNames so QSS gives them readable colors
    assert mw._strip_rows["A0.B"]["phase"].objectName() == "StripPhaseLabel"
    qss = open(__import__("os").path.join(
        __import__("gui_functions").resource_path("gui_styles.qss"))).read()
    for sel in ("QLabel#StripNameLabel", "QLabel#StripPhaseLabel", "QLabel#StripTimeLabel"):
        assert sel in qss
    mw._strip_finish("A0.B")
    assert len(mw._strip_rows) == 5
    assert mw._strip_more_label.text() == "+1 more updating…"
    mw._strip_clear()
    assert not mw._strip_rows and mw.progress_strip.isHidden()
    # toggle off: no rows are created
    mw.config.show_app_progress = False
    mw._on_app_progress("A1.B", "downloading")
    assert not mw._strip_rows
    win.close()


def test_live_tray_create_remove(canned, monkeypatch):
    import gui as gui_mod
    from types import SimpleNamespace

    class FakeTray:
        instances = []

        def __init__(self, icon, parent=None):
            self.shown = False
            self.deleted = False
            self.activated = SimpleNamespace(connect=lambda f: None)
            FakeTray.instances.append(self)

        @staticmethod
        def isSystemTrayAvailable():
            return True

        def show(self):
            self.shown = True

        def hide(self):
            self.shown = False

        def deleteLater(self):
            self.deleted = True

        def setParent(self, p):
            pass

        def setContextMenu(self, m):
            pass

        def setToolTip(self, t):
            self.tooltip = t

        def showMessage(self, title, msg):
            pass

    monkeypatch.setattr(gui_mod, "QSystemTrayIcon", FakeTray)
    mw, win = make_window(canned)
    mw.attach_tray_window(win)
    mw.config.minimize_to_tray = True
    mw._apply_tray()
    assert mw.tray_icon is not None and mw.tray_icon.shown
    assert mw.tray_notify is not None
    mw.config.minimize_to_tray = False
    mw._apply_tray()
    assert mw.tray_icon is None and mw.tray_notify is None
    assert FakeTray.instances[-1].deleted
    win.close()


def test_reminder_registration_mocked(monkeypatch):
    import gui as gui_mod
    calls = []
    monkeypatch.setattr(gui_mod, "_set_run_value", lambda n, c: calls.append(("set", n, c)))
    monkeypatch.setattr(gui_mod, "_delete_run_value", lambda n: calls.append(("del", n)))
    monkeypatch.setattr(gui_mod, "_reminder_run_command",
                        lambda: '"C:\\SU\\updater.exe" --start-in-tray')
    assert gui_mod.register_startup_reminder() is True
    assert calls == [("set", "SoftwareUpdaterReminder", '"C:\\SU\\updater.exe" --start-in-tray')]
    gui_mod.unregister_startup_reminder()
    assert calls[-1] == ("del", "SoftwareUpdaterReminder")
    # source/dev mode: no command -> skipped, nothing written
    monkeypatch.setattr(gui_mod, "_reminder_run_command", lambda: None)
    assert gui_mod.register_startup_reminder() is False
    assert len(calls) == 2


def test_settings_dialog_tooltips_and_new_toggles(canned, monkeypatch):
    from PyQt6.QtWidgets import QCheckBox, QPushButton
    import gui as gui_mod
    mw, win = make_window(canned)
    registered = []
    monkeypatch.setattr(gui_mod, "register_startup_reminder", lambda: registered.append(True) or True)
    monkeypatch.setattr(gui_mod, "unregister_startup_reminder", lambda: registered.append(False))
    captured = {}
    monkeypatch.setattr(QDialog, "exec", lambda self: captured.setdefault("d", self))
    mw.open_settings_dialog()
    dlg = captured["d"]
    buttons = {b.text(): b for b in dlg.findChildren(QPushButton)}
    assert "your winget pins" in buttons["Export config bundle…"].toolTip()
    assert "Replace your current" in buttons["Import config bundle…"].toolTip()
    assert "clipboard" in buttons["Copy diagnostics"].toolTip()
    assert "winget source update" in buttons["Repair winget sources"].toolTip()
    checks = {c.text(): c for c in dlg.findChildren(QCheckBox)}
    reminder = next(c for t, c in checks.items() if "logon" in t)
    assert not reminder.isChecked()  # off by default
    reminder.setChecked(True)
    assert mw.config.startup_reminder is True
    assert registered == [True]
    strip = next(c for t, c in checks.items() if "per-app progress" in t)
    assert strip.isChecked()  # on by default
    strip.setChecked(False)
    assert mw.config.show_app_progress is False
    dlg.close()
    win.close()
