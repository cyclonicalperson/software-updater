import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_spec_version_matches_app_version():
    from config import APP_VERSION
    spec = open(os.path.join(ROOT, "software_updater.spec"), encoding="utf-8").read()
    assert f"FileVersion', '{APP_VERSION}'" in spec
    assert f"ProductVersion', '{APP_VERSION}'" in spec


def test_requirements_pinned():
    txt = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
    assert re.search(r"PyQt6==\d+\.\d+\.\d+", txt)
    btxt = open(os.path.join(ROOT, "requirements-build.txt"), encoding="utf-8").read()
    assert re.search(r"PyInstaller==\d+\.\d+\.\d+", btxt)


def test_no_autoinstall_left():
    src = open(os.path.join(ROOT, "gui_functions.py"), encoding="utf-8").read()
    for bad in ("Install-Module", "Add-AppxPackage", "Get-WinGetPackage", "install_winget_cli"):
        assert bad not in src, bad


def test_build_assets_exist():
    for rel in ("build.ps1", "scripts/fetch_bundled_winget.ps1",
                "scripts/build-msix.ps1", "scripts/register_elevated_helper.ps1",
                "packaging/AppxManifest.xml", ".github/workflows/build.yml",
                "config.default.json"):
        assert os.path.isfile(os.path.join(ROOT, rel)), rel
