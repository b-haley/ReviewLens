"""Offline regression tests for queue capacity and transport denials."""

from unittest.mock import AsyncMock, Mock

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace, RunStatus
from reviewlens.marketplaces.live.contracts import AccessDenied, RateLimited
from reviewlens.marketplaces.live.transport import (
    COOLDOWN,
    DENIED,
    AccessRestriction,
    Transport,
)
from reviewlens.orchestration.scheduler import TaskQueue
from reviewlens.ui.service import AnalysisRequest


def test_failed_task_releases_queue_capacity(config_root):
    settings = load_settings(config_root)
    queue = TaskQueue(1)
    request = AnalysisRequest(Marketplace.WB, "5058902684", False, 1, 200)
    failed = queue.submit(request, settings)
    assert not queue.has_capacity
    started, _token = queue.start_next()
    assert started.run.id == failed.run.id
    finished = queue.finish(failed.run.id, error="test failure")
    assert finished.run.status == RunStatus.FAILED
    assert queue.active_id is None
    assert queue.token is None
    assert queue.has_capacity
    next_task = queue.submit(AnalysisRequest(Marketplace.WB, "1344645473", False, 1, 200), settings)
    assert queue.get(failed.run.id).run.status == RunStatus.FAILED
    assert not queue.has_capacity
    assert queue.start_next()[0].run.id == next_task.run.id


def test_pending_queue_still_bounded(config_root):
    queue = TaskQueue(1)
    settings = load_settings(config_root)
    request = AnalysisRequest(Marketplace.WB, "1344645473", False, 1, 200)
    queue.submit(request, settings)
    with pytest.raises(ValueError, match="Queue is full"):
        queue.submit(request, settings)


@pytest.mark.asyncio
async def test_server_denial_is_not_cleared_by_new_task(monkeypatch):
    restriction = AccessRestriction("HTTP 403")
    monkeypatch.setitem(DENIED, Marketplace.WB, restriction)
    transport = Transport.__new__(Transport)
    transport.market = Marketplace.WB
    transport._denial_reason = None
    transport.trace = Mock()
    transport.wait = AsyncMock()
    with pytest.raises(AccessDenied):
        await transport.gate()
    transport.wait.assert_not_awaited()
    assert DENIED[Marketplace.WB] == restriction


@pytest.mark.asyncio
async def test_rate_limit_is_not_cleared(monkeypatch):
    import time

    monkeypatch.setitem(DENIED, Marketplace.WB, AccessRestriction("HTTP 498", time.monotonic() + 30))
    monkeypatch.setitem(COOLDOWN, Marketplace.WB, time.monotonic() + 60)
    transport = Transport.__new__(Transport)
    transport.market = Marketplace.WB
    transport._denial_reason = None
    transport.trace = Mock()
    transport.wait = AsyncMock()
    with pytest.raises(RateLimited):
        await transport.gate()
    transport.wait.assert_not_awaited()


