import shutil
from pathlib import Path

import pytest


@pytest.fixture
def config_root(tmp_path: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / "config"
    for template in source.rglob("*.yaml.example"):
        relative = template.relative_to(source)
        target = tmp_path / "config" / relative.with_suffix("")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(template, target)
    return tmp_path
