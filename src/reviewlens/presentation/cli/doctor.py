from pathlib import Path
from uuid import uuid4

from reviewlens.bootstrap import bootstrap
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import resolve_job_settings
from reviewlens.domain.entities.run import Run
from reviewlens.domain.enums import RunStatus


def run_doctor(root: Path) -> None:
    context = bootstrap(root)
    print("CONFIG OK")
    settings = context.settings
    spec = resolve_job_settings({"marketplaces": ["wb"], "input_type": "query",
                                 "input_value": "doctor"}, settings)
    digest = build_analysis_config_hash(settings)
    run = Run(uuid4(), 1, settings.app.algorithm_version, digest)
    completed = run.transition(RunStatus.RUNNING).transition(RunStatus.COMPLETED)
    if completed.finished_at is None or spec.min_reviews > spec.review_limit:
        raise RuntimeError("Core invariant check failed")
    print("CORE OK")
    context.logger.info("doctor completed", extra={"event": "doctor_ok"})
