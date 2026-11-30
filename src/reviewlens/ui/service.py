"""Synthetic-only desktop use case; independent of Qt and storage."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.cli.analyze import showcase
from reviewlens.collectors.ozon import collect_ozon
from reviewlens.collectors.wb import collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.domain.enums import CardSort, Marketplace, ReviewSort
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource
from reviewlens.marketplaces.ozon.identity import parse_product_url as parse_ozon_url
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.identity import parse_product_url as parse_wb_url
from reviewlens.normalization.ozon_reviews import normalize_review as normalize_ozon
from reviewlens.normalization.wb_reviews import normalize_review as normalize_wb
from reviewlens.scoring.statistical import CardScore, analyze_card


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


@dataclass(frozen=True, slots=True)
class DesktopResult:
    marketplace: Marketplace
    algorithm_version: str
    cards: tuple[CardView, ...]
    source: str = "synthetic"
    warning: str = ""
    partial: bool = False


def _ignore_progress(message: str) -> None:
    pass


async def analyze_request(
    root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
    *, settings: Settings | None = None, challenge_budget: list[int] | None = None,
) -> DesktopResult:
    settings = settings if settings is not None else load_settings(root)
    if request.live:
        from reviewlens.marketplaces.live.service import analyze_live
        return await analyze_live(root, request, settings, progress, challenge_budget)
    limits = settings.collection.limits
    if not request.value.strip():
        raise ValueError("Укажите запрос или URL")
    if not (1 <= request.card_limit <= limits.max_cards
            and 1 <= request.review_limit <= limits.max_reviews):
        raise ValueError("Лимиты выходят за пределы конфигурации")
    if request.marketplace not in (Marketplace.WB, Marketplace.OZON):
        raise ValueError("Неизвестный маркетплейс")
    cfg = settings.wb if request.marketplace == Marketplace.WB else settings.ozon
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
    progress("Сбор синтетических карточек и отзывов…")
    if request.marketplace == Marketplace.WB:
        wb_source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
        wb_batches = await collect_wb(
            wb_source, query=query, nm_id=parse_wb_url(value) if request.by_url else None,
            card_limit=request.card_limit, review_limit=request.review_limit, max_pages=pages,
        )
        if request.showcase:
            if not wb_batches or not wb_batches[0].variants:
                raise ValueError("Нет карточки для демонстрации")
            wb_batches = (showcase(wb_batches[0]),)
        progress("Нормализация и статистический анализ…")
        for index, batch in enumerate(wb_batches, 1):
            progress(f"Анализ карточки {index}/{len(wb_batches)}…")
            revisions = tuple(normalize_wb(raw, batch.card, batch.variants,
                                           settings.app.normalization_version)[1]
                              for raw in batch.reviews)
            result = analyze_card(batch.card, batch.variants, revisions, settings,
                                  exhausted=batch.exhausted, min_reviews=limits.default_min_reviews,
                                  embeddings=embeddings)
            cards.append(CardView(batch.card.title, len(revisions), len(batch.variants),
                                  batch.exhausted, result))
    else:
        ozon_source = FixtureOzonSource.from_file(root / "tests/fixtures/ozon/synthetic.json")
        ozon_batches = await collect_ozon(
            ozon_source, query=query, sku=parse_ozon_url(value) if request.by_url else None,
            card_limit=request.card_limit, review_limit=request.review_limit, max_pages=pages,
        )
        progress("Нормализация и статистический анализ…")
        for index, ozon_batch in enumerate(ozon_batches, 1):
            progress(f"Анализ карточки {index}/{len(ozon_batches)}…")
            revisions = tuple(normalize_ozon(raw, ozon_batch.card, ozon_batch.variants,
                                             settings.app.normalization_version)[1]
                              for raw in ozon_batch.reviews)
            result = analyze_card(ozon_batch.card, ozon_batch.variants, revisions, settings,
                                  exhausted=ozon_batch.exhausted,
                                  min_reviews=limits.default_min_reviews, embeddings=embeddings)
            cards.append(CardView(ozon_batch.card.title, len(revisions), len(ozon_batch.variants),
                                  ozon_batch.exhausted, result))
    progress("Завершение анализа…")
    return DesktopResult(request.marketplace, settings.app.algorithm_version, tuple(cards))

# ReviewLens stage 10.1 patch applied
