"""Contract, headless and dependency regression checks for the migration."""
import ast
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from reviewlens.application.analysis_service import AnalysisService
from reviewlens.application.dto import AnalysisRequest
from reviewlens.application.jobs import JobService
from reviewlens.application.serialization import public_data
from reviewlens.collection.contracts import Capabilities, CollectedSample
from reviewlens.collection.registry import MarketplaceRegistry, default_registry
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity


class FixtureAdapter:
    marketplace = Marketplace("fixture-b")
    capabilities = Capabilities()

    def recognizes(self, value):
        return value.startswith("https://fixture.invalid/")

    async def collect(self, root, request, settings, progress):
        progress("collecting fixture")
        card = Card(CardIdentity(self.marketplace, "42"), "Example", "https://fixture.invalid/42")
        variant = Variant(self.marketplace, "42", card.id, "Example", brand="Test", model_name="Model")
        revision = ReviewRevision(card.id, 1, card.id, "hash", "v1", variant_id_at_collection=variant.id,
                                  rating=5, published_at=datetime(2026, 1, 1, tzinfo=UTC))
        return (CollectedSample(card, (variant,), (revision,), "fixture-b", exhausted=True),)


@pytest.mark.asyncio
async def test_second_marketplace_and_public_result(config_root):
    registry = default_registry()
    registry.register(FixtureAdapter())
    assert registry.identify("https://fixture.invalid/42") == Marketplace("fixture-b")
    assert CardIdentity(Marketplace.WB, "42") != CardIdentity(Marketplace("fixture-b"), "42")
    assert TypeAdapter(Marketplace).validate_python("fixture-b") == Marketplace("fixture-b")
    with pytest.raises(ValueError):
        registry.register(FixtureAdapter())
    service = AnalysisService(config_root, registry)
    request = AnalysisRequest(Marketplace("fixture-b"), "42", False, 1, 10)
    report = await service.analyze(request)
    assert report.cards[0].reviews == 1
    assert report.marketplace == Marketplace("fixture-b")
    data = public_data(report)
    assert "review_evidence" not in data["cards"][0]
    json.dumps(data, allow_nan=False)


@pytest.mark.asyncio
async def test_headless_jobs_and_cancellation(config_root):
    jobs = JobService(AnalysisService(config_root, MarketplaceRegistry((FixtureAdapter(),))))
    request = AnalysisRequest(Marketplace("fixture-b"), "42", False, 1, 10)
    first, second = jobs.submit(request), jobs.submit(request)
    jobs.cancel(second)
    await jobs.drain()
    assert jobs.status(first)["status"] == "completed"
    assert jobs.status(second)["status"] == "cancelled"
    assert jobs.result(first)["cards"][0]["reviews"] == 1
    assert jobs.result(second) is None
    assert jobs.events(first)[0]["sequence"] == 1
    assert jobs.events(second) == ()
    jobs.clear_finished()
    assert not jobs.queue.tasks


@pytest.mark.asyncio
async def test_running_cancellation(config_root):
    entered = asyncio.Event()
    class Waiting(FixtureAdapter):
        async def collect(self, root, request, settings, progress):
            entered.set()
            await asyncio.sleep(30)
    jobs = JobService(AnalysisService(config_root, MarketplaceRegistry((Waiting(),))))
    key = jobs.submit(AnalysisRequest(Marketplace("fixture-b"), "42", False, 1, 10))
    runner = asyncio.create_task(jobs.run_next())
    await asyncio.wait_for(entered.wait(), 2)
    jobs.cancel(key)
    await asyncio.wait_for(runner, 3)
    assert jobs.status(key)["status"] == "cancelled"


def test_core_import_boundaries():
    root = Path(__file__).resolve().parents[2] / "src/reviewlens"
    for layer in ("domain", "application", "analysis", "collection", "storage", "reporting", "scoring", "grouping"):
        for path in (root / layer).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    assert not name.startswith(("reviewlens.ui", "reviewlens.cli", "reviewlens.presentation", "PySide6")), (path, name)
                    if layer == "domain":
                        assert not name.startswith(("reviewlens.application", "reviewlens.collection", "reviewlens.storage", "sqlalchemy", "playwright")), (path, name)
                    if layer == "analysis":
                        assert not name.startswith("reviewlens.collection"), (path, name)


def test_legacy_import_identity():
    from reviewlens.application.dto import AnalysisRequest as New
    from reviewlens.application.scheduler import TaskQueue as NewQueue
    from reviewlens.orchestration.scheduler import TaskQueue as OldQueue
    from reviewlens.ui.service import AnalysisRequest as Old
    assert Old is New and OldQueue is NewQueue
