# Live smoke tests against the real winget on this machine.
# Opt-in only (slow, machine-dependent): RUN_LIVE_WINGET=1 pytest tests/test_live.py
import os

import pytest

import gui_functions as gf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_WINGET") != "1",
    reason="set RUN_LIVE_WINGET=1 to run against real winget",
)


def test_real_winget_found():
    assert gf.find_winget()


def test_real_installed_apps():
    apps = gf.get_installed_apps()
    assert len(apps) > 20
    assert all("id" in a and "name" in a for a in apps)


def test_real_upgrade_list_invariants():
    apps = gf.get_installed_apps()
    ups = gf.get_upgrade_list(apps, [], pinned_ids=set())
    for u in ups:
        assert u["available"] and u["available"] != u["version"]
        assert " " not in u["id"]


def test_real_pin_list_parses():
    assert isinstance(gf.get_pinned_ids(), set)
