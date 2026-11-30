import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from reviewlens.cli.app import app


def test_doctor_without_network(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError("Unexpected network operation")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    result = CliRunner().invoke(app, ["doctor", "--root", str(config_root)])
    assert result.exit_code == 0, result.output
    assert "CONFIG OK" in result.output and "CORE OK" in result.output
    assert (config_root / "var/logs/app.log").is_file()


def test_doctor_missing_config(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["doctor", "--root", str(tmp_path)])
    assert result.exit_code == 2
    assert "CONFIG ERROR" in result.output
