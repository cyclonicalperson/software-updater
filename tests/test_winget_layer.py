import subprocess

import gui_functions as gf
from conftest import make_table

LIST_OUT = make_table([
    ("7-Zip 25.01 (x64)", "7zip.7zip", "25.01", "26.06", "winget"),
    ("WindowsAppRuntime.2", "Microsoft.WindowsAppRuntime.2", "2.6.5.0", "2.7.0", "winget"),
    ("WindowsAppRuntime.2", "Microsoft.WindowsAppRuntime.2", "2.6.5.0", "", "winget"),
    ("Adobe Photoshop 2025", r"ARP\Machine\X86\PHSP_26_3", "26.3.0.156"),
    ("Old Tool", "Old.Tool", "1.0", "winget"),
]) + "5 upgrades available.\n"

UPGRADE_OUT = make_table([
    ("7-Zip 25.01 (x64)", "7zip.7zip", "25.01", "26.06", "winget"),
    ("Viber", "Rakuten.Viber", "28.2.0.0", "29.9.2.0", "winget"),
]) + "2 upgrades available.\n1 package(s) have version numbers that cannot be determined. Use --include-unknown to see all results.\n"


class FakeRun:
    """subprocess.run stand-in dispatching on winget subcommand."""

    def __init__(self, outputs):
        self.outputs = outputs  # subcommand token -> stdout
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        joined = " ".join(cmd)
        for key, out in self.outputs.items():
            if key in joined:
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def patch_run(monkeypatch, outputs):
    fake = FakeRun(outputs)
    monkeypatch.setattr(gf.subprocess, "run", fake)
    monkeypatch.setattr(gf, "find_winget", lambda: "winget")
    monkeypatch.setattr(gf, "winget_cmd", lambda *a: ["winget", *a])
    return fake


def test_get_installed_apps_parses_and_dedupes(monkeypatch):
    patch_run(monkeypatch, {"list": LIST_OUT})
    apps = gf.get_installed_apps()
    by_id = {a["id"]: a for a in apps}
    assert by_id["7zip.7zip"]["available"] == "26.06"
    # duplicate WindowsAppRuntime rows (one without available) collapse,
    # keeping the row that carries the available version
    assert [a for a in apps if a["id"] == "Microsoft.WindowsAppRuntime.2"][0]["available"] == "2.7.0"
    assert len([a for a in apps if a["id"] == "Microsoft.WindowsAppRuntime.2"]) == 1
    # ARP ids are marked unsupported (empty source)
    assert by_id[r"ARP\Machine\X86\PHSP_26_3"]["source"] == ""
    # 4-column row: trailing "winget" is a source, not a version
    assert by_id["Old.Tool"]["source"] == "winget"
    assert by_id["Old.Tool"]["available"] == ""


def test_get_installed_apps_failure_returns_empty(monkeypatch):
    def boom(*a, **kw):
        raise subprocess.CalledProcessError(1, a)
    monkeypatch.setattr(gf.subprocess, "run", boom)
    monkeypatch.setattr(gf, "find_winget", lambda: "winget")
    monkeypatch.setattr(gf, "winget_cmd", lambda *a: ["winget", *a])
    assert gf.get_installed_apps() == []


def test_get_upgrade_list_filters_exclusions_and_pins(monkeypatch):
    patch_run(monkeypatch, {"upgrade": UPGRADE_OUT, "pin list": "There are no pins configured."})
    installed = [
        {"name": "7-Zip", "id": "7zip.7zip", "version": "25.01", "available": "26.06", "source": "winget"},
        {"name": "Viber", "id": "Rakuten.Viber", "version": "28.2.0.0", "available": "29.9.2.0", "source": "winget"},
    ]
    ups = gf.get_upgrade_list(installed, [], pinned_ids=set())
    assert {u["id"] for u in ups} == {"7zip.7zip", "Rakuten.Viber"}
    ups = gf.get_upgrade_list(installed, [{"id": "Rakuten.Viber", "name": "Viber"}], pinned_ids=set())
    assert [u["id"] for u in ups] == ["7zip.7zip"]
    ups = gf.get_upgrade_list(installed, [], pinned_ids={"7zip.7zip"})
    # Pinned apps stay visible, annotated (GUI greys them out / excludes from runs)
    assert {u["id"] for u in ups} == {"7zip.7zip", "Rakuten.Viber"}
    assert [u for u in ups if u["id"] == "7zip.7zip"][0]["pinned"] is True
    assert [u for u in ups if u["id"] == "Rakuten.Viber"][0]["pinned"] is False


def test_get_upgrade_list_no_upgrades(monkeypatch):
    patch_run(monkeypatch, {"upgrade": "No available upgrade found.\nNo newer package versions are available from the configured sources.\n",
                            "pin list": "There are no pins configured."})
    assert gf.get_upgrade_list([], [], pinned_ids=set()) == []


def test_get_update_list_fallback_guards(monkeypatch):
    apps = [
        {"id": "A.B", "name": "A", "version": "1.0", "available": "2.0", "source": "winget"},
        {"id": "C.D", "name": "C", "version": "1.0", "available": "1.0", "source": "winget"},  # phantom guard
        {"id": "E.F", "name": "E", "version": "1.0", "available": "", "source": "winget"},
        {"id": "G.H", "name": "G", "version": "1.0", "available": "2.0", "source": "winget"},  # excluded
    ]
    out = gf.get_update_list(apps, [{"id": "G.H", "name": "G"}], pinned_ids=set())
    assert [a["id"] for a in out] == ["A.B"]


def test_winget_cmd_locale_gating(monkeypatch):
    monkeypatch.setattr(gf, "find_winget", lambda: "winget")
    gf._WINGET_VERSION = (1, 30, 320)
    assert gf.winget_cmd("list")[-2:] == ["--output-locale", "en-US"]
    gf._WINGET_VERSION = (1, 12, 0)
    assert "--output-locale" not in gf.winget_cmd("list")
    gf._WINGET_VERSION = None


def test_elevated_task_and_queue(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(gf.subprocess, "run", fake_run)
    assert gf.elevated_task_available() is True
    assert gf.queue_elevated_upgrades(["A.B", "C.D"]) is True
    import json
    queued = json.load(open(tmp_path / gf.ELEVATED_QUEUE))
    assert queued == ["A.B", "C.D"]
    assert any("/Run" in " ".join(c) for c in calls)


def test_installed_cache_and_invalidate(monkeypatch):
    fake = patch_run(monkeypatch, {"list": LIST_OUT})
    gf.get_installed_apps()
    gf.get_installed_apps()
    list_calls = [c for c in fake.calls if "list" in " ".join(c)]
    assert len(list_calls) == 1
    gf.invalidate_caches()
    gf.get_installed_apps()
    assert len([c for c in fake.calls if "list" in " ".join(c)]) == 2


def test_office_guidance_and_tasklist_parse():
    s = gf._format_office_guidance("16.0.20326.20468", "16.0.20430.20146",
                                   "492350f6-3a01-4f97-b9c0-c7c6ddf67d60")
    assert "Monthly Enterprise Channel" in s and "16.0.20326.20468" in s
    assert gf._parse_tasklist_running("INFO: No tasks\n", "OneDrive.exe") is False
    assert gf._parse_tasklist_running("OneDrive.exe 1234 Console", "OneDrive.exe") is True


def test_source_repair(monkeypatch):
    fake = patch_run(monkeypatch, {"source update": "done", "source list": "winget                  https://example"})
    rc, out = gf.repair_sources()
    assert rc == 0 and "done" in out
    assert "example" in gf.winget_sources()


def test_show_package_and_diagnostics(monkeypatch):
    patch_run(monkeypatch, {"show": "Found X [A.B] Version 2.0\nPublisher: Acme\n"})
    assert "Publisher: Acme" in gf.show_package("A.B")
    diag = gf.collect_diagnostics()
    assert "winget:" in diag and "app.log" in diag
