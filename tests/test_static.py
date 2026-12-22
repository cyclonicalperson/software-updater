import os
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_spec_version_matches_app_version():
    from config import APP_VERSION
    spec = open(os.path.join(ROOT, "software_updater.spec"), encoding="utf-8").read()
    assert f'"FileVersion", "{APP_VERSION}"' in spec
    assert f'"ProductVersion", "{APP_VERSION}"' in spec


def test_pyproject_version_matches_app_version():
    from config import APP_VERSION
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        assert tomllib.load(f)["project"]["version"] == APP_VERSION


def test_dependencies_locked():
    with open(os.path.join(ROOT, "uv.lock"), "rb") as f:
        packages = {p["name"]: p for p in tomllib.load(f)["package"]}
    for name in ("pyqt6", "pyqt6-qt6", "pyqt6-sip", "pyinstaller"):
        assert all(w["hash"].startswith("sha256:") for w in packages[name]["wheels"]), name


def test_no_autoinstall_left():
    src = open(os.path.join(ROOT, "src", "gui_functions.py"), encoding="utf-8").read()
    for bad in ("Install-Module", "Add-AppxPackage", "Get-WinGetPackage", "install_winget_cli"):
        assert bad not in src, bad


def test_build_assets_exist():
    for rel in ("build.ps1", "scripts/fetch_bundled_winget.ps1",
                "scripts/build-msix.ps1", "scripts/register_elevated_helper.ps1",
                "packaging/AppxManifest.xml", ".github/workflows/build.yml",
                "src/config.default.json"):
        assert os.path.isfile(os.path.join(ROOT, rel)), rel
