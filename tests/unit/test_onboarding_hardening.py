from pathlib import Path

import pytest

from ml import absa_archive
from scripts.clean_install_source import NEW_FILES, configure, copy_source
from scripts.prepare_local import DB_PASSWORD_KEYS, prepare_local

ROOT = Path(__file__).resolve().parents[2]


def test_isolated_config_ports_and_passwords(tmp_path):
    import shutil

    shutil.copytree(ROOT / "config", tmp_path / "config", ignore=shutil.ignore_patterns("*.yaml", "*.json"))
    (tmp_path / ".vscode").mkdir()
    for name in (".env.example", "compose.yaml.example", ".vscode/settings.json.example", ".vscode/launch.json.example"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    configure(tmp_path, 25001, 25002)
    config = (tmp_path / "config/database.yaml").read_text(encoding="utf-8")
    assert "port: 25001" in config and "test_port: 25002" in config
    original = (tmp_path / ".env").read_bytes()
    entries = dict(line.split("=", 1) for line in original.decode().splitlines() if "=" in line and not line.startswith("#"))
    assert len({entries[key] for key in DB_PASSWORD_KEYS}) == 6
    assert entries["REVIEWLENS_DATABASE__PORT"] == "25001"
    prepare_local(tmp_path)
    assert (tmp_path / ".env").read_bytes() == original


def test_archive_verify_detects_different_bundle(tmp_path):
    bundle = tmp_path / "bundle"
    for name in absa_archive.FILES:
        path = bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    archive = tmp_path / "model.zip"
    absa_archive.pack(bundle, archive, bundle / absa_archive.CARD)
    absa_archive.verify(archive, bundle)
    (bundle / "heads.safetensors").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="Archive differs"):
        absa_archive.verify(archive, bundle)


def test_clean_copy_does_not_copy_local_state(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    tracked = ["README.md", ".env.example", ".env", "config/app.yaml", "data/models/private.bin", "config/app.yaml.example"]
    for name in set(tracked) | set(NEW_FILES):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    monkeypatch.setattr("scripts.clean_install_source.subprocess.check_output", lambda *a, **k: b"\0".join(n.encode() for n in tracked) + b"\0")
    dest = tmp_path / "clean"
    copy_source(root, dest)
    assert (dest / "README.md").is_file()
    assert (dest / ".env.example").is_file()
    assert (dest / "config/app.yaml.example").is_file()
    assert not (dest / ".env").exists()
    assert not (dest / "data").exists()
    assert not (dest / "config/app.yaml").exists()
