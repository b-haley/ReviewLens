"""WB synthetic orchestration, preserving the original fixture baseline."""

from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from reviewlens.analysis.absa import AbsaRuntime
from reviewlens.analysis.engine import analyze_sample
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.application.dto import AnalysisRequest, CardView, DesktopResult
from reviewlens.collection.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.collection.marketplaces.wb.fixture_collector import collect_wb
from reviewlens.collection.marketplaces.wb.fixtures import showcase
from reviewlens.collection.marketplaces.wb.identity import (
    parse_product_url as parse_wb_url,
)
from reviewlens.collection.marketplaces.wb.normalization import (
    normalize_review as normalize_wb,
)
from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.domain.enums import CardSort, Marketplace, ReviewSort


def _ignore_progress(message: str) -> None:
    pass


async def analyze_synthetic(
    root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
    *, settings: Settings | None = None, challenge_budget: list[int] | None = None,
    absa_runtime: AbsaRuntime | None = None,
) -> DesktopResult:
    settings = settings if settings is not None else load_settings(root)
    limits = settings.collection.limits
    if not request.value.strip():
        raise ValueError("Укажите запрос или URL")
    if not (1 <= request.card_limit <= limits.max_cards
            and 1 <= request.review_limit <= limits.max_reviews):
        raise ValueError("Лимиты выходят за пределы конфигурации")
    if request.marketplace != Marketplace.WB:
        raise ValueError("Неизвестный маркетплейс")
    cfg = settings.wb
    if not cfg.enabled or cfg.source.mode != "synthetic":
        raise ValueError("Доступен только включённый synthetic-источник")
    sorting = settings.collection.sorting
    if (sorting.default_card_sort != CardSort.RELEVANCE
            or sorting.default_review_sort != ReviewSort.NEWEST):
        raise ValueError("Синтетический источник поддерживает relevance/newest")
    if request.showcase and (request.marketplace != Marketplace.WB or request.by_url
                             or request.review_limit < 60):
        raise ValueError("Демонстрация требует WB, поиск и лимит не менее 60 отзывов")
    value = request.value.strip()
    query = None if request.by_url else value
    pages = settings.collection.pagination.max_pages_per_scope
    cards: list[CardView] = []
    embeddings = EmbeddingService(
        root, settings, checkpoint=lambda: progress("Семантический анализ…"),
    ) if settings.semantic.enabled else None
    collection_start = perf_counter()
    progress("Сбор синтетических карточек и отзывов…")
    wb_source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
    wb_batches = await collect_wb(
        wb_source, query=query, nm_id=parse_wb_url(value) if request.by_url else None,
        card_limit=request.card_limit, review_limit=request.review_limit, max_pages=pages,
    )
    if request.showcase:
        if not wb_batches or not wb_batches[0].variants:
            raise ValueError("Нет карточки для демонстрации")
        wb_batches = (showcase(wb_batches[0]),)
    collection_seconds = perf_counter() - collection_start
    analysis_start = perf_counter()
    progress("Нормализация и статистический анализ…")
    for index, batch in enumerate(wb_batches, 1):
        progress(f"Анализ карточки {index}/{len(wb_batches)}…")
        revisions = tuple(normalize_wb(raw, batch.card, batch.variants,
                                       settings.app.normalization_version)[1]
                          for raw in batch.reviews)
        computed = await analyze_sample(
            batch.card, batch.variants, revisions, settings,
            exhausted=(request.all_reviews or request.showcase) and batch.exhausted,
            live=False, all_reviews=request.all_reviews, embeddings=embeddings,
            progress=progress,
        )
        cards.append(CardView(batch.card.title, len(revisions), len(batch.variants),
                              batch.exhausted, computed.score,
                              all_reviews=request.all_reviews, short_text_max_tokens=settings.analysis.short_text_max_tokens, target_sample_size=settings.scoring.target_sample_size,
                              review_evidence=computed.evidence, content_metrics=computed.content))
    progress("Завершение анализа…")
    return DesktopResult(request.marketplace, settings.app.algorithm_version, tuple(cards),
                         collection_seconds=collection_seconds,
                         analysis_seconds=perf_counter() - analysis_start)
