"""Create a local configuration and independent database passwords once."""

import os
import secrets
from pathlib import Path

DB_PASSWORD_KEYS = {
    f"REVIEWLENS_{prefix}DB_{role}"
    for prefix in ("", "TEST_")
    for role in ("PASSWORD", "MIGRATION_PASSWORD", "ADMIN_PASSWORD")
}


def _create(path: Path, content: bytes, *, mode: int = 0o666) -> None:
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if os.name == "nt":
        flags |= os.O_BINARY
    try:
        fd = os.open(path, flags, mode)
    except FileExistsError:
        if not path.is_file():
            raise
        return
    with os.fdopen(fd, "wb") as file:
        file.write(content)
    print(f"CREATED {path.name}")


def prepare_local(root: Path) -> None:
    templates = [
        *sorted((root / "config").rglob("*.example")),
        root / "compose.yaml.example",
        root / ".vscode/settings.json.example", root / ".vscode/launch.json.example",
    ]
    for source in templates:
        _create(source.with_suffix(""), source.read_bytes())

    env = root / ".env"
    if env.is_file():
        print("PRESERVED .env (existing credentials are never rotated automatically)")
        return
    template = (root / ".env.example").read_text(encoding="utf-8-sig").splitlines()
    keys = [line.partition("=")[0] for line in template if not line.startswith("#")]
    if any(keys.count(key) != 1 for key in DB_PASSWORD_KEYS):
        raise ValueError("Invalid database password fields in .env.example")
    content = []
    for line in template:
        key = line.partition("=")[0]
        content.append(f"{key}={secrets.token_hex(32)}" if key in DB_PASSWORD_KEYS else line)
    _create(env, ("\n".join(content) + "\n").encode("utf-8"), mode=0o600)


if __name__ == "__main__":
    prepare_local(Path(__file__).resolve().parents[1])
