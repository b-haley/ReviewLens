"""Build a report from a completed, captured desktop attempt."""

from dataclasses import asdict, replace
from typing import Any

from reviewlens.domain.enums import RunStatus
from reviewlens.orchestration.scheduler import Task

NOTICE = "Score отражает выраженность паттернов, а не вероятность накрутки."


def _public_card(card):
    # Evidence is session-only and can contain original review text; do not export it implicitly.
    data = asdict(replace(card, review_evidence=None, review_model_decisions=None))
    data.pop('review_evidence', None)
    data.pop('review_model_decisions', None)
    return data


def build_report(task: Task) -> dict[str, Any]:
    if task.run.status not in (RunStatus.COMPLETED, RunStatus.PARTIAL) or task.result is None:
        raise ValueError("Only completed tasks can be exported")
    run = task.run
    request = task.request
    result = task.result
    semantic = task.settings.semantic
    return {
        "schema_version": 1,
        "source": result.source,
        "partial": result.partial,
        "warning": result.warning,
        "notice": NOTICE,
        "run": {
            "job_id": str(run.job_id), "run_id": str(run.id),
            "attempt": run.attempt_number, "status": run.status.value,
            "algorithm_version": run.algorithm_version,
            "config_hash": run.effective_config_hash,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        },
        "parameters": {
            "marketplace": request.marketplace.value,
            "input_type": "product_url" if request.by_url else ("article" if request.live and request.value.isdecimal() else "query"),
            "card_limit": request.card_limit, "review_limit": None if request.all_reviews else request.review_limit,
            "all_reviews": request.all_reviews,
            "showcase": request.showcase, "semantic_enabled": semantic.enabled,
            "model_name": semantic.model.name if semantic.enabled else None,
            "model_revision": semantic.model.revision if semantic.enabled else None,
        },
        "timing": {
            "elapsed_seconds": result.elapsed_seconds,
            "collection_seconds": result.collection_seconds,
            "analysis_seconds": result.analysis_seconds,
        },
        "cards": [_public_card(card) for card in result.cards],
    }
