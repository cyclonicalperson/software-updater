import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def qapp():
    return QApplication([])


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Redirect every config/exclusions write to a per-test tmp dir."""
    cfg_file = str(tmp_path / "config.json")
    monkeypatch.setenv("SOFTWARE_UPDATER_CONFIG_DIR", str(tmp_path))

    import config as config_mod
    import gui_functions as gf

    _real_load = config_mod.load_config
    _real_save = config_mod.save_config

    def _load(path=None):
        return _real_load(path or cfg_file)

    def _save(cfg, path=None):
        _real_save(cfg, path or cfg_file)

    monkeypatch.setattr(config_mod, "save_config", _save)
    gf.invalidate_caches()
    try:
        import gui as gui_mod
        monkeypatch.setattr(gui_mod, "load_config", lambda path=None: _load(path))
        monkeypatch.setattr(gui_mod, "save_config", _save)
    except Exception:
        pass
    yield tmp_path


def make_table(rows, widths=(44, 34, 17, 17)):
    """Render a winget-style fixed-width table from row tuples."""
    headers = ("Name", "Id", "Version", "Available", "Source")[: len(rows[0])] if rows else ()
    def fmt(cells):
        out = ""
        for i, c in enumerate(cells):
            w = widths[i] if i < len(widths) else 15
            out += str(c).ljust(w) if i < len(cells) - 1 else str(c)
        return out.rstrip()
    lines = [fmt(headers), "-" * 110]
    lines += [fmt(r) for r in rows]
    return "\n".join(lines) + "\n"
