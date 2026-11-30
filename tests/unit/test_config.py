from pathlib import Path

import pytest

from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings, resolve_job_settings
from reviewlens.domain.exceptions import ConfigurationError


def test_yaml_and_environment_priority(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings(config_root).collection.limits.default_cards == 10
    (config_root / ".env").write_text("REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS=11\n")
    assert load_settings(config_root).collection.limits.default_cards == 11
    monkeypatch.setenv("REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS", "12")
    settings = load_settings(config_root)
    spec = resolve_job_settings({"marketplaces": ["wb"], "input_type": "query",
                                 "input_value": "test", "card_limit": 13}, settings)
    assert settings.collection.limits.default_cards == 12
    assert spec.card_limit == 13


def test_invalid_configuration(config_root: Path) -> None:
    path = config_root / "config/collection.yaml"
    path.write_text(path.read_text().replace("default_min_reviews: 30", "default_min_reviews: 300"))
    with pytest.raises(ConfigurationError):
        load_settings(config_root)


def test_analysis_hash(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = build_analysis_config_hash(load_settings(config_root))
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "test-only-not-a-real-secret")
    assert build_analysis_config_hash(load_settings(config_root)) == first
    monkeypatch.setenv("REVIEWLENS_SCORING__TARGET_SAMPLE_SIZE", "200")
    assert build_analysis_config_hash(load_settings(config_root)) != first
