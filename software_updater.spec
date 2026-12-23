# -*- mode: python ; coding: utf-8 -*-
import os
from types import SimpleNamespace

import pefile
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

# pefile runs a full garbage collection after every DLL it reads, which took
# half of the build time. PyInstaller turns that off too, but only later on.
pefile.gc = SimpleNamespace(collect=lambda: None)

_datas = [
    ("src/icon.ico", "."),
    ("src/gui_styles.qss", "."),
    ("src/settings.ico", "."),
    ("src/config.default.json", "."),
]
# Two variants (see build.ps1): Standard (no bundled winget, for the
# normal Windows 10 1809+/11 installs that ship it via App Installer)
# and Bundled (includes src/bundled-winget/, for LTSC/Server/Store-less
# systems). Selected by env so a stray bundled-winget\ folder can
# never leak into a Standard build.
_BUNDLED = os.environ.get("SOFTWARE_UPDATER_BUNDLED_WINGET") == "1"
_NAME = "Software Updater (Bundled Winget)" if _BUNDLED else "Software Updater"
if _BUNDLED:
    if not os.path.isfile(os.path.join("src", "bundled-winget", "winget.exe")):
        raise SystemExit(
            "Bundled variant requested but src\\bundled-winget\\winget.exe "
            "is missing -- run scripts\\fetch_bundled_winget.ps1 first."
        )
    _datas.append(("src/bundled-winget", "bundled-winget"))
# optional parts of the standard library that nothing here uses
_EXCLUDES = ["bz2", "decimal", "_pydecimal", "lzma", "multiprocessing", "unittest", "xml"]
_ONEFILE = os.environ.get("SOFTWARE_UPDATER_ONEFILE") == "1"

a = Analysis(
    ["src/gui.py"],
    pathex=[],
    binaries=[],
    datas=_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=_EXCLUDES,
    noarchive=False,
    optimize=0,
    upx_dir="upx-5.0.0-win64",
)

# PyQt6 brings all of Qt's extras along, the app only needs the Windows
# platform and style plugins and .ico support. PNG support is built into Qt.
_QT = "PyQt6/Qt6/"
_KEEP_PLUGINS = ("platforms/qwindows.dll", "styles/", "imageformats/qico.dll")
_DROP_DLLS = ("opengl32sw.dll", "Qt6Network.dll", "Qt6Svg.dll")


def _needed(entry):
    name = entry[0].replace("\\", "/")
    if name.startswith(_QT + "plugins/"):
        return name.removeprefix(_QT + "plugins/").startswith(_KEEP_PLUGINS)
    return not name.startswith(_QT + "translations/") and not name.endswith(_DROP_DLLS)


a.binaries = [entry for entry in a.binaries if _needed(entry)]
a.datas = [entry for entry in a.datas if _needed(entry)]
pyz = PYZ(a.pure)

_exe_kwargs = dict(
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["src/icon.ico"],
    version=VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=(1, 0, 0, 0),
            prodvers=(1, 0, 0, 0),
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "Arsenijevic Dev"),
                            StringStruct("FileDescription", "Software Updater"),
                            StringStruct("FileVersion", "2.1.0"),
                            StringStruct("InternalName", "SoftwareUpdater"),
                            StringStruct("OriginalFilename", "SoftwareUpdater.exe"),
                            StringStruct("ProductName", "Software Updater"),
                            StringStruct("ProductVersion", "2.1.0"),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    ),
    windowed=True,
)

# Default: one-directory build (faster start, fewer AV heuristic
# false-positives than one-file self-extraction). One-file via
# SOFTWARE_UPDATER_ONEFILE=1 (see build.ps1 -OneFile).
if _ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=_NAME, **_exe_kwargs)
else:
    exe = EXE(pyz, a.scripts, name=_NAME, exclude_binaries=True, **_exe_kwargs)
    coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name=_NAME)
