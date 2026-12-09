"""Public headless analysis entry point for Desktop, CLI and future API."""
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from reviewlens.analysis.absa import AbsaRuntime, AbsaService
from reviewlens.analysis.engine import analyze_sample
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.dto import AnalysisReport, AnalysisRequest, CardView
from reviewlens.application.scheduler import CancellationToken, Task
from reviewlens.collection.registry import default_registry
from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings


def _ignore_progress(message: str) -> None:
    pass


class AnalysisService:
    def __init__(self, root: Path, registry=None):
        self.root = root.resolve()
        self.registry = registry if registry is not None else default_registry()

    async def analyze(self, request: AnalysisRequest, progress=_ignore_progress, *,
                      settings=None, challenge_budget=None, absa_runtime=None) -> AnalysisReport:
        settings = settings if settings is not None else load_settings(self.root)
        limits = settings.collection.limits
        if not request.value.strip() or not (1 <= request.card_limit <= limits.max_cards
                and 1 <= request.review_limit <= limits.max_reviews):
            raise ValueError("Invalid analysis input or limits")
        if "://" in request.value and self.registry.identify(request.value.strip()) != request.marketplace:
            raise ValueError("URL belongs to a different marketplace")
        adapter = self.registry.get(request.marketplace)
        started = perf_counter()
        # Normalized collection is the preferred contract for new adapters.
        if hasattr(adapter, "collect"):
            report = await self._normalized(adapter, request, settings, progress, absa_runtime)
        else:
            report = await adapter.analyze(self.root, request, settings, progress,
                                           challenge_budget=challenge_budget, absa_runtime=absa_runtime)
        return replace(report, elapsed_seconds=perf_counter() - started)

    async def _normalized(self, adapter, request, settings, progress, absa_runtime):
        started = perf_counter()
        samples = await adapter.collect(self.root, request, settings, progress)
        collection_seconds = perf_counter() - started
        if len(samples) > request.card_limit:
            raise ValueError("Adapter exceeded card limit")
        started = perf_counter()
        cards = []
        embeddings = EmbeddingService(self.root, settings) if settings.semantic.enabled else None
        absa = AbsaService(self.root, absa_runtime) if request.live else None
        for sample in samples:
            if sample.card.identity.marketplace != request.marketplace or any(
                v.marketplace != request.marketplace or v.card_id != sample.card.id for v in sample.variants
            ) or any(r.card_id_at_collection != sample.card.id for r in sample.revisions):
                raise ValueError("Adapter returned mixed marketplace/card identities")
            if len(sample.revisions) > settings.collection.limits.max_reviews or (
                not request.all_reviews and len(sample.revisions) > request.review_limit
            ):
                raise ValueError("Adapter exceeded review limit")
            progress(f"Analysis: {sample.card.title}")
            computed = await analyze_sample(sample.card, sample.variants, sample.revisions, settings,
                exhausted=sample.exhausted if not request.live else request.all_reviews and sample.exhausted and sample.confirmed_sku,
                live=request.live, all_reviews=request.all_reviews, embeddings=embeddings, absa=absa,
                chronological_complete=sample.chronological_complete and sample.confirmed_sku, progress=progress)
            cards.append(CardView(sample.card.title, len(sample.revisions), len(sample.variants),
                sample.exhausted, computed.score, source=sample.source, stop_reason=sample.stop_reason,
                content_metrics=computed.content, review_evidence=computed.evidence,
                review_model_decisions=computed.decisions, temporal_observations=computed.temporal,
                all_reviews=request.all_reviews, short_text_max_tokens=settings.analysis.short_text_max_tokens,
                target_sample_size=settings.scoring.target_sample_size))
        return AnalysisReport(request.marketplace, settings.app.algorithm_version, tuple(cards),
            source="live" if request.live else "synthetic", partial=not cards or any(not c.exhausted for c in cards),
            collection_seconds=collection_seconds, analysis_seconds=perf_counter()-started)


async def analyze_request(root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
                          *, settings: Settings | None = None, challenge_budget: list[int] | None = None,
                          absa_runtime: AbsaRuntime | None = None) -> AnalysisReport:
    return await AnalysisService(root).analyze(request, progress, settings=settings,
        challenge_budget=challenge_budget, absa_runtime=absa_runtime)


async def execute_analysis_task(service: AnalysisService, task: Task, token: CancellationToken,
                                progress: Callable[[str], None] = _ignore_progress, *,
                                challenge_budget: list[int] | None = None,
                                absa_runtime: AbsaRuntime | None = None) -> AnalysisReport:
    """Shared execution and cancellation boundary; UI adapters only deliver progress/results."""
    token.checkpoint()
    return await run_cancellable(service.analyze(
        task.request, progress, settings=task.settings, challenge_budget=challenge_budget,
        absa_runtime=absa_runtime), token)
