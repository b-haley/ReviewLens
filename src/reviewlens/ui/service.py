"""Desktop analysis use case, with synthetic and live sources."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import perf_counter
from uuid import UUID

from reviewlens.analysis.absa import AbsaRuntime, Prediction
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.cli.analyze import showcase
from reviewlens.collectors.wb import collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.domain.enums import CardSort, Marketplace, ReviewSort
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.identity import parse_product_url as parse_wb_url
from reviewlens.normalization.wb_reviews import normalize_review as normalize_wb
from reviewlens.scoring.statistical import CardScore, analyze_card
from reviewlens.ui.content_metrics import ContentMetrics, analyze_content


@dataclass(frozen=True, slots=True)
class AnalysisRequest:
    marketplace: Marketplace
    value: str
    by_url: bool
    card_limit: int
    review_limit: int
    showcase: bool = False
    live: bool = False
    source_mode: str | None = None
    all_reviews: bool = False
    show_browser: bool = True


@dataclass(frozen=True, slots=True)
class CardView:
    title: str
    reviews: int
    variants: int
    exhausted: bool
    result: CardScore
    source: str = "synthetic"
    stop_reason: str | None = None
    source_pool: int | None = None
    source_total: int | None = None
    unattributed: int = 0
    other_sku: int = 0
    collected_at: str | None = None
    captcha_presentations: int = 0
    content_metrics: ContentMetrics | None = None
    all_reviews: bool = False
    short_text_max_tokens: int | None = None
    target_sample_size: int | None = None
    product_metadata: dict[str, str] | None = None
    image_online: bool = False
    product_sku: int | None = None
    review_evidence: dict | None = field(default=None, compare=False, repr=False)
    temporal_observations: tuple[dict, ...] | None = None
    dated_reviews: int | None = None
    photo_known: int | None = None
    collection_seconds: float | None = field(default=None, compare=False)
    analysis_seconds: float | None = field(default=None, compare=False)
    review_model_decisions: dict[UUID, Prediction] | None = field(default=None, compare=False, repr=False)
    selected_variant: str | None = None
    selected_variant_sku: int | None = None


@dataclass(frozen=True, slots=True)
class DesktopResult:
    marketplace: Marketplace
    algorithm_version: str
    cards: tuple[CardView, ...]
    source: str = "synthetic"
    warning: str = ""
    partial: bool = False
    elapsed_seconds: float | None = field(default=None, compare=False)
    collection_seconds: float | None = field(default=None, compare=False)
    analysis_seconds: float | None = field(default=None, compare=False)


def _ignore_progress(message: str) -> None:
    pass


async def _analyze_request(
    root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
    *, settings: Settings | None = None, challenge_budget: list[int] | None = None,
    absa_runtime: AbsaRuntime | None = None,
) -> DesktopResult:
    settings = settings if settings is not None else load_settings(root)
    if request.live:
        from reviewlens.marketplaces.live.service import analyze_live
        return await analyze_live(root, request, settings, progress, challenge_budget, absa_runtime=absa_runtime)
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
        evidence = {}
        result = analyze_card(batch.card, batch.variants, revisions, settings,
                              exhausted=(request.all_reviews or request.showcase) and batch.exhausted, min_reviews=limits.default_min_reviews,
                              embeddings=embeddings, evidence=evidence)
        # Fixture demonstrations retain the phrase-based baseline for reproducibility.
        cards.append(CardView(batch.card.title, len(revisions), len(batch.variants),
                              batch.exhausted, result,
                              all_reviews=request.all_reviews, short_text_max_tokens=settings.analysis.short_text_max_tokens, target_sample_size=settings.scoring.target_sample_size,
                              review_evidence=evidence,
                              content_metrics=analyze_content(batch.card.title, revisions, embeddings=embeddings, evidence=evidence)))
    progress("Завершение анализа…")
    return DesktopResult(request.marketplace, settings.app.algorithm_version, tuple(cards),
                         collection_seconds=collection_seconds,
                         analysis_seconds=perf_counter() - analysis_start)




async def analyze_request(
    root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
    *, settings: Settings | None = None, challenge_budget: list[int] | None = None,
    absa_runtime: AbsaRuntime | None = None,
) -> DesktopResult:
    started = perf_counter()
    result = await _analyze_request(root, request, progress, settings=settings,
                                    challenge_budget=challenge_budget, absa_runtime=absa_runtime)
    return replace(result, elapsed_seconds=perf_counter() - started)
