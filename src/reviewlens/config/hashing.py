import hashlib
import json

from reviewlens.config.schemas import Settings


def _digest(payload: object) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_analysis_config_hash(settings: Settings) -> str:
    payload = settings.model_dump(mode="json", include={"analysis", "scoring", "grouping", "semantic"})
    return _digest(payload)


def build_effective_config_hash(settings: Settings) -> str:
    # Credentials belong to the separate Secrets model, not Settings.
    return _digest(settings.model_dump(mode="json"))


def build_settings_snapshot(settings: Settings) -> str:
    """Serialize non-secret settings into an immutable string for Job/Run."""
    return json.dumps(settings.model_dump(mode="json"), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"), allow_nan=False)
