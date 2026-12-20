import json
import os

import gui_functions as gf
from config import AppConfig, load_config, save_config


def test_config_roundtrip_and_clamp(tmp_path):
    p = str(tmp_path / "sub" / "config.json")
    save_config(AppConfig(concurrent_updates=99, sequential_updates=True), p)
    cfg = load_config(p)
    assert cfg.concurrent_updates == 10  # clamped to range
    assert cfg.sequential_updates is True
    assert cfg.update_timeout_minutes == 30


def test_config_corrupt_falls_back(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_config(str(p)) == AppConfig()


def test_config_seeded_from_bundled_default(tmp_path):
    p = str(tmp_path / "config.json")
    load_config(p)
    assert os.path.isfile(p)
    assert json.load(open(p))["concurrent_updates"] == 2


def test_bundle_export_import(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setenv("SOFTWARE_UPDATER_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.json").write_text('{"x": 1}', encoding="utf-8")
    (tmp_path / "exclusions.json").write_text('[{"name": "Foo"}]', encoding="utf-8")

    def fake_run(cmd, **kw):
        joined = " ".join(cmd)
        if "pin" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout="Fake.App 1.0 winget Gating\n", stderr="")
        if "source" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout="winget  https://example\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(gf.subprocess, "run", fake_run)
    monkeypatch.setattr(gf, "winget_cmd", lambda *a: ["winget", *a])
    bundle = str(tmp_path / "bundle.zip")
    gf.export_bundle(bundle)
    (tmp_path / "config.json").unlink()
    (tmp_path / "exclusions.json").unlink()
    pin_calls = []
    monkeypatch.setattr(gf, "pin_package", lambda pid, ver=None: pin_calls.append((pid, ver)) or True)
    monkeypatch.setattr(gf, "get_installed_apps",
                        lambda force=False: [{"id": "Fake.App", "version": "1.0"}])
    restored = gf.import_bundle(bundle)
    assert "config.json" in restored and "exclusions.json" in restored
    assert json.load(open(tmp_path / "config.json")) == {"x": 1}
    assert pin_calls == [("Fake.App", "1.0")]
    assert any("winget pins" in r for r in restored)
