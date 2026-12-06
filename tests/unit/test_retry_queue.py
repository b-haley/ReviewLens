"""A failed task must not consume queue capacity or deduplicate identical input."""

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace, RunStatus
from reviewlens.orchestration.scheduler import TaskQueue
from reviewlens.ui.service import AnalysisRequest


@pytest.mark.parametrize("error", ["ContractError", "BrowserError", "TimeoutError", "NoReviews"])
def test_same_request_after_technical_failure(config_root, error):
    queue = TaskQueue(1)
    settings = load_settings(config_root)
    request = AnalysisRequest(Marketplace.WB, "5058902684", False, 1, 200)
    first = queue.submit(request, settings)
    assert queue.start_next()[0].run.id == first.run.id
    assert queue.finish(first.run.id, error=error).run.status == RunStatus.FAILED
    assert queue.active_id is None and queue.token is None and queue.has_capacity
    second = queue.submit(request, settings)
    assert second.run.id != first.run.id
    assert queue.start_next()[0].run.id == second.run.id
