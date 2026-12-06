from pathlib import Path

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace, RunStatus
from reviewlens.orchestration.scheduler import Cancelled, TaskQueue
from reviewlens.ui.service import AnalysisRequest, DesktopResult


def test_fifo_and_result(config_root: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(3)
    req = AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60)
    first = queue.submit(req, settings)
    second = queue.submit(req, settings)
    assert queue.start_next()[0].run.id == first.run.id
    assert queue.start_next() is None
    result = DesktopResult(Marketplace.WB, settings.app.algorithm_version, ())
    finished = queue.finish(first.run.id, result=result)
    assert finished.run.status == RunStatus.COMPLETED
    assert finished.result is result
    assert queue.start_next()[0].run.id == second.run.id


def test_cancel_running_and_pending(config_root: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(3)
    req = AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60)
    first = queue.submit(req, settings)
    pending = queue.submit(req, settings)
    _, token = queue.start_next()
    queue.cancel(pending.run.id)
    assert queue.get(pending.run.id).run.status == RunStatus.CANCELLED
    queue.cancel(first.run.id)
    assert queue.get(first.run.id).run.status == RunStatus.CANCELLING
    with pytest.raises(Cancelled):
        token.checkpoint()
    result = DesktopResult(Marketplace.WB, settings.app.algorithm_version, ())
    final = queue.finish(first.run.id, result=result)
    assert final.run.status == RunStatus.CANCELLED and final.result is None
    assert queue.start_next() is None


def test_failure_retry_capacity_and_clear(config_root: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(2)
    req = AnalysisRequest(Marketplace.WB, "speakers", False, 1, 60)
    task = queue.submit(req, settings)
    queue.start_next()
    failed = queue.finish(task.run.id, error="ValueError")
    assert failed.run.status == RunStatus.FAILED
    retried = queue.retry(task.run.id)
    assert retried.run.id != task.run.id
    assert retried.run.job_id == task.run.job_id
    assert retried.run.attempt_number == 2
    assert retried.run.effective_config_hash == task.run.effective_config_hash
    assert retried.request == req
    independent = queue.submit(req, settings)
    with pytest.raises(ValueError):
        queue.submit(req, settings)
    queue.clear_finished()
    assert queue.tasks == (retried, independent)


def test_settings_are_captured(config_root: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(2)
    task = queue.submit(AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60), settings)
    assert task.settings is not settings
    settings.wb.source.base_urls["test"] = "changed"
    assert "test" not in task.settings.wb.source.base_urls
