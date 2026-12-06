import re
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest

from ml import absa_archive
from scripts.prepare_local import DB_PASSWORD_KEYS, prepare_local

ROOT = Path(__file__).resolve().parents[2]


def test_prepare_local_generates_and_preserves_passwords(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config", ignore=shutil.ignore_patterns("*.yaml", "*.json"))
    (tmp_path / ".vscode").mkdir()
    for path in (".env.example", "compose.yaml.example", ".vscode/settings.json.example", ".vscode/launch.json.example"):
        shutil.copyfile(ROOT / path, tmp_path / path)

    prepare_local(tmp_path)
    env = tmp_path / ".env"
    original = env.read_bytes()
    entries = dict(
        line.split("=", 1) for line in original.decode().splitlines() if "=" in line and not line.startswith("#")
    )
    passwords = {entries[key] for key in DB_PASSWORD_KEYS}
    assert len(passwords) == 6
    assert all(re.fullmatch(r"[a-f0-9]{64}", password) for password in passwords)
    compose = tmp_path / "compose.yaml"
    compose.write_text("# local config", encoding="utf-8")

    prepare_local(tmp_path)
    assert env.read_bytes() == original
    assert compose.read_text(encoding="utf-8") == "# local config"
    assert (tmp_path / "config" / "absa.json").is_file()


def test_archive_rejects_unexpected_entry_before_installing_bundle(tmp_path):
    bundle = tmp_path / "bundle"
    for name in absa_archive.FILES:
        path = bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    archive = tmp_path / "v4.zip"
    absa_archive.pack(bundle, archive, bundle / absa_archive.CARD)
    installed = absa_archive.install(archive, tmp_path / "models")
    assert (installed / "base/model.safetensors").read_text(encoding="utf-8") == "base/model.safetensors"

    with ZipFile(archive, "a") as source:
        source.writestr(f"{absa_archive.BUNDLE}/../unexpected", "unexpected")
    destination = tmp_path / "invalid"
    with pytest.raises(ValueError, match="Unexpected archive entries"):
        absa_archive.install(archive, destination)
    assert not destination.exists()
