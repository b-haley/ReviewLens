from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from reviewlens.config.schemas import Secrets, Settings
from reviewlens.domain.entities.job import JobSpec
from reviewlens.domain.exceptions import ConfigurationError, DomainError
from reviewlens.domain.value_objects import JobLimits

_FILES = {
    "app": "app.yaml", "database": "database.yaml", "cache": "cache.yaml",
    "collection": "collection.yaml", "grouping": "grouping.yaml", "analysis": "analysis.yaml",
    "scoring": "scoring.yaml", "semantic": "models.yaml", "logging": "logging.yaml",
    "wb": "marketplaces/wb.yaml", "ozon": "marketplaces/ozon.yaml",
}


def load_settings(root: Path | None = None) -> Settings:
    project = (root or Path.cwd()).resolve()
    data: dict[str, Any] = {}
    for key, name in _FILES.items():
        path = project / "config" / name
        try:
            payload = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            raise ConfigurationError(f"Cannot read config/{name}") from exc
        except (yaml.YAMLError, UnicodeError) as exc:
            raise ConfigurationError(f"Invalid YAML in config/{name}") from exc
        if not isinstance(payload, dict):
            raise ConfigurationError(f"Expected a mapping in config/{name}")
        data[key] = payload
    try:
        settings = Settings(_env_file=project / ".env", _env_file_encoding="utf-8-sig", **data)
    except ValidationError as exc:
        # Never display raw inputs: a misconfigured file may contain credentials.
        locations = [".".join(map(str, e["loc"])) for e in exc.errors(include_input=False)]
        raise ConfigurationError("Invalid settings: " + ", ".join(locations)) from None
    except ValueError:
        raise ConfigurationError("Invalid environment settings") from None
    report = validate_settings(settings, project)
    if not report.ok:
        raise ConfigurationError("; ".join(report.errors))
    return settings


@dataclass(frozen=True, slots=True)
class ValidationReport:
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_settings(settings: Settings, root: Path | None = None) -> ValidationReport:
    project = (root or Path.cwd()).resolve()
    var = (project / settings.app.var_dir).resolve()
    if not var.is_relative_to(project / "var"):
        return ValidationReport(("app.var_dir must stay inside project var/",))
    return ValidationReport()


def load_secrets(root: Path | None = None) -> Secrets:
    project = (root or Path.cwd()).resolve()
    return Secrets(_env_file=project / ".env", _env_file_encoding="utf-8-sig")


def resolve_job_settings(request: dict[str, Any], settings: Settings) -> JobSpec:
    from pydantic import TypeAdapter

    defaults = settings.collection.limits
    values = {
        "card_limit": defaults.default_cards, "review_limit": defaults.default_reviews,
        "min_reviews": defaults.default_min_reviews,
        "card_sort": settings.collection.sorting.default_card_sort,
        "review_sort": settings.collection.sorting.default_review_sort,
        "analysis_profile": settings.analysis.default_profile,
        "cache_mode": settings.cache.default_mode,
    }
    if set(request) - set(JobSpec.__dataclass_fields__):
        raise ConfigurationError("Unknown Job parameter")
    try:
        spec = TypeAdapter(JobSpec).validate_python(values | request)
        spec.validate(JobLimits(defaults.max_cards, defaults.max_reviews))
    except (ValidationError, DomainError):
        raise ConfigurationError("Invalid Job parameters") from None
    return spec
