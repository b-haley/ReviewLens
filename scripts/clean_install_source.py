"""Copy tracked source into an isolated folder without local state or credentials."""

import argparse
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from scripts.prepare_local import prepare_local

NEW_FILES = (
    "scripts/clean_install_source.py",
    "scripts/verify_clean_install.ps1",
    "scripts/pack_absa.ps1",
    "tests/unit/test_onboarding_hardening.py",
    "tests/unit/conftest.py",
)


def copy_source(root: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    names = {name.decode("utf-8") for name in tracked.split(b"\0") if name}
    destination.mkdir(parents=True)
    for name in sorted(names | set(NEW_FILES)):
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("Invalid source path")
        first = rel.parts[0]
        if (first in {"data", "artifacts", "var", "models", "backups", ".git", "compose.yaml"}
                or first.startswith((".venv", ".env")) and name != ".env.example"
                or first in {"config", ".vscode"} and not name.endswith(".example")):
            continue
        source = root / name
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"Missing or unsafe tracked source: {name}")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def configure(destination: Path, main_port: int, test_port: int) -> None:
    if main_port == test_port or not all(1024 < p < 65536 for p in (main_port, test_port)):
        raise ValueError("Invalid isolated ports")
    prepare_local(destination)
    config = destination / "config/database.yaml"
    content = config.read_text(encoding="utf-8")
    content = content.replace("port: 15432", f"port: {main_port}", 1)
    content = content.replace("test_port: 15433", f"test_port: {test_port}", 1)
    config.write_text(content, encoding="utf-8")
    with (destination / ".env").open("a", encoding="utf-8") as env:
        env.write(f"REVIEWLENS_DATABASE__PORT={main_port}\nREVIEWLENS_DATABASE__TEST_PORT={test_port}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--ports", nargs=2, type=int)
    args = parser.parse_args()
    copy_source(Path(__file__).resolve().parents[1], args.destination)
    if args.ports:
        configure(args.destination, *args.ports)
