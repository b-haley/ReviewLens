import logging
from dataclasses import dataclass
from pathlib import Path

from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.observability.logging import configure_logging


@dataclass(frozen=True, slots=True)
class AppContext:
    root: Path
    settings: Settings
    logger: logging.Logger


def bootstrap(root: Path | None = None) -> AppContext:
    project = (root or Path.cwd()).resolve()
    settings = load_settings(project)
    var = (project / settings.app.var_dir).resolve()
    logger = configure_logging(var / "logs", settings.logging)
    return AppContext(project, settings, logger)


def build_services(root: Path | None = None, *, registry=None, capacity=8):
    """Composition entry for future web and headless clients."""
    from reviewlens.application.analysis_service import AnalysisService
    from reviewlens.application.jobs import JobService

    analysis = AnalysisService((root or Path.cwd()).resolve(), registry)
    return analysis, JobService(analysis, capacity)
