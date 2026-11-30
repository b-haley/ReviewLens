from pathlib import Path

import pytest

from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.storage.database import database_url


def test_database_urls(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "fake:@/#%")
    monkeypatch.setenv("REVIEWLENS_TEST_DB_MIGRATION_PASSWORD", "test-placeholder")
    main = database_url(config_root)
    test = database_url(config_root, target="test", migration=True)
    assert main.password == "fake:@/#%"
    assert "fake:" not in str(main)
    assert main.username == "reviewlens_app"
    assert test.database == "reviewlens_test" and test.port != main.port
    assert test.username == "reviewlens_test_migrate"


def test_missing_password(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "")
    with pytest.raises(ConfigurationError):
        database_url(config_root)
