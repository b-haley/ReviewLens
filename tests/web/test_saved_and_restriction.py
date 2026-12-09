import json
from datetime import UTC, datetime

import pytest

from reviewlens.collection.marketplaces.wb.contracts import LiveError
from reviewlens.collection.marketplaces.wb.saved_snapshot import saved_snapshot


def test_saved_snapshot_from_desktop_diagnostics(tmp_path):
    folder = tmp_path / "var/diagnostics/dom-pools"
    folder.mkdir(parents=True)
    data = {"schema_version": 1, "observation_version": 4, "marketplace": "wb", "page_sku": 450923644,
            "scope": "wb_all", "sort_policy": "page_default", "observed_at": datetime.now(UTC).isoformat(),
            "title": "Test", "count": 2, "reviews": [{"text": "good"}, {"text": "bad"}]}
    (folder / "wb-450923644-snapshot.json").write_text(json.dumps(data), encoding="utf-8")
    sample = saved_snapshot(tmp_path, 450923644, 1)
    assert sample["count"] == 1 and sample["reviews"] == [{"text": "good"}]
    assert sample["stop_reason"] == "saved_snapshot" and not sample["coverage_confirmed"]
    with pytest.raises(LiveError):
        saved_snapshot(tmp_path, 123, 1)
    data["variant_sku"] = 42
    (folder / "wb-450923644-snapshot.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(LiveError):
        saved_snapshot(tmp_path, 450923644, 1)


@pytest.mark.asyncio
async def test_shared_task_runner():
    from unittest.mock import AsyncMock, Mock

    from reviewlens.application.analysis_service import execute_analysis_task
    from reviewlens.application.scheduler import CancellationToken, Cancelled

    task = Mock()
    service = Mock()
    service.analyze = AsyncMock(return_value="report")
    token = CancellationToken()
    progress = Mock()
    assert await execute_analysis_task(service, task, token, progress) == "report"
    service.analyze.assert_awaited_once_with(task.request, progress, settings=task.settings,
                                           challenge_budget=None, absa_runtime=None)
    token.cancel()
    with pytest.raises(Cancelled):
        await execute_analysis_task(service, task, token, progress)
    assert service.analyze.await_count == 1
