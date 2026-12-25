import asyncio

import pytest

import updater
from updater import UpdateManager


class _FakeStream:
    """Async stream with the read(n) surface _drain_process consumes."""

    def __init__(self, data=b"", delay=0):
        self._data, self._delay = data, delay

    async def read(self, n=-1):
        if self._delay:
            await asyncio.sleep(self._delay)
            self._delay = 0
        chunk, self._data = self._data[:4096], self._data[4096:]
        return chunk


class FakeProc:
    def __init__(self, out="", rc=0, delay=0):
        self._out, self.returncode, self._delay = out.encode(), rc, delay
        self.killed = False
        self.stdout = _FakeStream(self._out, delay)
        self.stderr = _FakeStream(b"")

    async def communicate(self):
        if self._delay:
            await asyncio.sleep(self._delay)
        return self._out, b""

    async def wait(self):
        return self.returncode

    def kill(self):
        self.killed = True

    def terminate(self):
        self.killed = True


@pytest.fixture
def manager():
    return UpdateManager(1)


def run_outcome(manager, monkeypatch, proc, app=None):
    async def fake_exec(*cmd, **kw):
        return proc
    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    return asyncio.run(manager.winget_update(app or {"id": "X.Y", "name": "X"}))


def test_classify_success(manager, monkeypatch):
    assert run_outcome(manager, monkeypatch, FakeProc("Successfully installed", 0)) == manager.SUCCESS


def test_classify_restart_required(manager, monkeypatch):
    assert run_outcome(manager, monkeypatch, FakeProc("installed", 3010)) == manager.RESTART_REQUIRED
    assert run_outcome(manager, monkeypatch, FakeProc("installed", 1641)) == manager.RESTART_REQUIRED


def test_classify_no_applicable(manager, monkeypatch):
    proc = FakeProc("No applicable upgrade found.\nA newer package version is available...", 2316632107)
    assert run_outcome(manager, monkeypatch, proc) == manager.NO_APPLICABLE


def test_classify_needs_admin(manager, monkeypatch):
    proc = FakeProc("Installer failed: administrator privileges are required", 2147958056)
    assert run_outcome(manager, monkeypatch, proc) == manager.NEEDS_ADMIN


def test_classify_timeout_kills_process(manager, monkeypatch):
    manager.timeout_seconds = 0.05
    proc = FakeProc("slow", 0, delay=5)
    assert run_outcome(manager, monkeypatch, proc) == manager.TIMEOUT
    assert proc.killed


def test_no_fallback_after_installer_failure(manager, monkeypatch):
    calls = []

    async def fake_exec(*cmd, **kw):
        calls.append(cmd)
        return FakeProc("Installer failed: administrator privileges are required", 1)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    asyncio.run(manager.winget_update({"id": "X.Y", "name": "X"}))
    assert len(calls) == 1  # --name must not re-run the same installer


def test_classify_no_upgrade_and_failed(manager, monkeypatch):
    assert run_outcome(manager, monkeypatch, FakeProc("No available upgrade found.", 0)) == manager.NO_UPGRADE
    assert run_outcome(manager, monkeypatch, FakeProc("installer exploded", 1)) == manager.FAILED
    assert run_outcome(manager, monkeypatch, FakeProc("You cancelled the installation", 1)) == manager.CANCELLED


def test_request_stop_kills_processes(manager):
    proc = FakeProc()
    manager._processes.add(proc)
    manager.request_stop()
    assert manager.stop_requested is True
    assert proc.killed


def test_concurrency_limit_respected():
    from updater import UpdateManager as UM
    state = {"active": 0, "peak": 0}

    class SlowProc:
        returncode = 0

        def __init__(self):
            self.stdout = _FakeStream(b"Successfully installed", delay=0.05)
            self.stderr = _FakeStream(b"")
            self._finished = False

        async def communicate(self):
            await asyncio.sleep(0.05)
            state["active"] -= 1
            return b"Successfully installed", b""

        async def wait(self):
            if not self._finished:
                self._finished = True
                state["active"] -= 1
            return 0

        def kill(self):
            pass

        def terminate(self):
            pass

    async def fake_exec(*cmd, **kw):
        state["active"] += 1
        state["peak"] = max(state["peak"], state["active"])
        return SlowProc()

    import updater as up
    orig = up.asyncio.create_subprocess_exec
    up.asyncio.create_subprocess_exec = fake_exec
    try:
        m = UM(2)
        apps = [{"id": f"A{i}.B", "name": f"App{i}"} for i in range(6)]
        asyncio.run(m.check_and_install(apps))
    finally:
        up.asyncio.create_subprocess_exec = orig
    assert state["peak"] <= 2
    assert m.completed_count == 6


def test_progress_signals(manager, monkeypatch):
    events = []
    manager.update_progress.connect(lambda p, msg: events.append((p, msg)))
    manager.completed.connect(lambda: events.append(("done", "")))
    async def fake_exec(*cmd, **kw):
        return FakeProc("Successfully installed", 0)
    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    # winget_cmd may invoke real find_winget --version; harmless locally.
    asyncio.run(manager.check_and_install([{"id": "A.B", "name": "App"}]))
    assert events[-1] == ("done", "")
    assert any("Installer reported success" in m for _, m in events)


def test_scope_retry_when_version_unchanged(monkeypatch):
    from conftest import make_table
    calls = []
    list_old = make_table([("App", "A.B", "1.0", "2.0", "winget")])

    async def fake_exec(*cmd, **kw):
        joined = " ".join(cmd)
        calls.append(cmd)
        if " list " in f" {joined} ":
            return FakeProc(list_old, 0)
        return FakeProc("Successfully installed", 0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    m = UpdateManager(1, retry_other_scope=True)
    app = {"id": "A.B", "name": "App", "available": "2.0"}
    assert asyncio.run(m.winget_update(app)) == m.SUCCESS
    assert any("--scope" in c and "user" in c for c in calls)


def test_no_scope_retry_when_version_already_new(monkeypatch):
    from conftest import make_table
    calls = []
    list_new = make_table([("App", "A.B", "2.0", "", "winget")])

    async def fake_exec(*cmd, **kw):
        calls.append(cmd)
        if " list " in f" {' '.join(cmd)} ":
            return FakeProc(list_new, 0)
        return FakeProc("Successfully installed", 0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    m = UpdateManager(1, retry_other_scope=True)
    app = {"id": "A.B", "name": "App", "available": "2.0"}
    # Immediate verification sees the new version: confirmed, no scope retry.
    assert asyncio.run(m.winget_update(app)) == m.VERIFIED
    assert not any("--scope" in c for c in calls)


def test_scope_retry_then_verified(monkeypatch):
    from conftest import make_table
    state = {"scoped": False}

    async def fake_exec(*cmd, **kw):
        joined = " ".join(cmd)
        if " list " in f" {joined} ":
            ver = "2.0" if state["scoped"] else "1.0"
            return FakeProc(make_table([("App", "A.B", ver, "", "winget")]), 0)
        if "--scope" in joined:
            state["scoped"] = True
            return FakeProc("Successfully installed", 0)
        return FakeProc("Successfully installed", 0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    m = UpdateManager(1, retry_other_scope=True)
    app = {"id": "A.B", "name": "App", "available": "2.0"}
    assert asyncio.run(m.winget_update(app)) == m.VERIFIED
    assert state["scoped"]


def test_classify_user_scope_admin_and_tech_changed(manager, monkeypatch):
    proc = FakeProc("The requested operation is not permitted from an administrator "
                    "context on packages installed within the user scope.", 2316632189)
    assert run_outcome(manager, monkeypatch, proc) == manager.USER_SCOPE_ADMIN
    proc = FakeProc("A newer version was found, but the install technology is different "
                    "from the current version installed.", 2316632206)
    assert run_outcome(manager, monkeypatch, proc) == manager.TECH_CHANGED


def test_classify_cancelled_variants(manager, monkeypatch):
    assert run_outcome(manager, monkeypatch, FakeProc("Installation abandoned", 1)) == manager.CANCELLED
    assert run_outcome(manager, monkeypatch,
                       FakeProc("0x800704c7 : The operation was canceled by the user.", 1)) == manager.CANCELLED


def test_no_user_scope_retry_when_not_installed_per_user(monkeypatch):
    from conftest import make_table
    calls = []
    list_old = make_table([("App", "A.B", "1.0", "2.0", "winget")])

    async def fake_exec(*cmd, **kw):
        joined = " ".join(cmd)
        calls.append(cmd)
        if " list " in f" {joined} ":
            # user-scope query finds nothing (machine-scope install)
            if "--scope" in joined:
                return FakeProc("No package found matching input criteria.", 0)
            return FakeProc(list_old, 0)
        return FakeProc("Successfully installed", 0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    m = UpdateManager(1, retry_other_scope=True)
    app = {"id": "A.B", "name": "App", "available": "2.0"}
    assert asyncio.run(m.winget_update(app)) == m.SUCCESS
    # only the scope *query* may carry --scope; no upgrade retry
    upgrades = [c for c in calls if "upgrade" in c]
    assert not any("--scope" in c for c in upgrades)


def test_fallback_only_when_not_found(manager, monkeypatch):
    calls = []
    seq = [FakeProc("No installed package found matching.", 0), FakeProc("Successfully installed", 0)]

    async def fake_exec(*cmd, **kw):
        calls.append(cmd)
        return seq.pop(0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    assert asyncio.run(manager.winget_update({"id": "X.Y", "name": "X"})) == manager.SUCCESS
    assert len(calls) == 2


def test_app_progress_phase_markers(manager, monkeypatch):
    phases = []
    manager.app_progress.connect(lambda app_id, phase: phases.append((app_id, phase)))
    out = ("Downloading https://example.invalid/app.msi\r\n"
           "Successfully verified installer hash\r\n"
           "Successfully installed")
    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec",
                        lambda *a, **k: _coro(FakeProc(out, 0)))
    assert asyncio.run(manager.winget_update({"id": "P.Q", "name": "App"})) == manager.SUCCESS
    assert ("P.Q", "downloading") in phases
    assert ("P.Q", "installing") in phases
    # unknown precedes the markers; verifying is emitted before re-check.
    assert ("P.Q", "verifying") in phases
    assert phases.index(("P.Q", "downloading")) < phases.index(("P.Q", "installing"))


async def _coro(value):
    return value


def test_unknown_version_retries_with_include_unknown(manager, monkeypatch):
    calls = []
    seq = [FakeProc("This package's version number cannot be determined. "
                    "To upgrade it anyway, add the argument --include-unknown "
                    "to your previous command.", 2316632107),
           FakeProc("Successfully installed", 0)]

    async def fake_exec(*cmd, **kw):
        calls.append(cmd)
        return seq.pop(0)

    monkeypatch.setattr(updater.asyncio, "create_subprocess_exec", fake_exec)
    assert asyncio.run(manager.winget_update({"id": "OpenAL", "name": "OpenAL"})) == manager.SUCCESS
    assert "--include-unknown" in calls[1]
    assert "--include-unknown" not in calls[0]
