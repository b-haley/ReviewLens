"""Integrate live collection with the existing desktop use case and scoring."""
import asyncio
import os
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from reviewlens.analysis.absa import AbsaService
from reviewlens.analysis.observed_temporal import observed_temporal, scoring_settings
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.domain.enums import CacheMode
from reviewlens.marketplaces.live.completion import collection_complete
from reviewlens.marketplaces.live.contracts import (
    AccessDenied,
    Batch,
    LiveError,
    Product,
    parse_input,
)
from reviewlens.marketplaces.live.source import Storefront
from reviewlens.marketplaces.live.transport import LiveConfig, Transport
from reviewlens.scoring.statistical import analyze_card
from reviewlens.storage.live import (
    cache_path,
    entities,
    normalized,
    save_batch,
    write_cache,
)
from reviewlens.ui.content_metrics import analyze_model_content


def cached(path: Path, adapter, ttl: float, offline: bool):
    if not path.is_file() or (not offline and time.time() - path.stat().st_mtime > ttl * 3600):
        return None
    try:
        return adapter.validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None


def recover_cached_batch(root, market, sku, review_limit, source_key):
    """Use a previously saved same-SKU sample, never a new network request."""
    adapter = TypeAdapter(Batch)
    candidates = []
    for mode in ("auto", "http", "browser"):
        key = source_key | {"source_mode": mode}
        path = cache_path(root, "reviews", [market.value, sku, review_limit, key])
        batch = cached(path, adapter, 0, True)
        if (batch is not None and batch.product.marketplace == market and batch.product.sku == sku
                and batch.reviews and all(review.sku == sku for review in batch.reviews)):
            candidates.append(batch)
    if not candidates:
        return None
    batch = max(candidates, key=lambda item: item.collected_at)
    return batch.model_copy(update={"exhausted": False, "stop_reason": "access_denied_cached",
                                    "transport": f"cache:{batch.transport}"})


async def discover_live(root, market, value, limit, settings, progress, challenge_budget=None, source_mode=None):
    cfg = LiveConfig.load(root)
    if source_mode is not None:
        cfg = LiveConfig.model_validate(cfg.model_dump() | {"source_mode": source_mode})
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(root / "var/browser"))
    market, sku, value = parse_input(market, value)
    if not 1 <= limit <= settings.collection.limits.max_cards:
        raise LiveError("Лимит поиска выходит за пределы конфигурации")
    offline = settings.cache.default_mode in (CacheMode.OFFLINE, CacheMode.REANALYZE)
    key = cfg.model_dump(mode="json")
    key["adapter_version"] = "live-v1"
    path = cache_path(root, "discovery", [market.value, sku, value, limit, key])
    adapter = TypeAdapter(tuple[Product, ...])
    products = cached(path, adapter, settings.cache.discovery_ttl_hours, offline) if settings.cache.default_mode != CacheMode.REFRESH else None
    if products is not None:
        return products
    if offline:
        raise LiveError("Offline: выдача не сохранена")
    transport = Transport(cfg, market, progress, challenge_budget, root=root)
    try:
        transport.trace("discovery_started", sku=sku, limit=limit)
        products = await Storefront(transport).discover(sku, value, limit, settings.collection.pagination.max_pages_per_scope)
        transport.trace("discovery_finished", count=len(products))
        write_cache(path, adapter.dump_json(products).decode())
        return products
    except Exception as exc:
        transport.trace("operation_stopped", error=type(exc).__name__)
        raise
    finally:
        await transport.close()


async def analyze_live(root, request, settings, progress: Callable[[str], None], challenge_budget=None, *, absa_runtime=None):
    # Local import prevents a circular dependency with desktop DTOs.
    from reviewlens.ui.service import CardView, DesktopResult

    market, sku, value = parse_input(request.marketplace, request.value)
    limits = settings.collection.limits
    if not 1 <= request.card_limit <= limits.max_cards or not 1 <= request.review_limit <= limits.max_reviews:
        raise LiveError("Лимиты выходят за пределы конфигурации")
    cfg = LiveConfig.load(root)
    if request.source_mode is not None:
        cfg = LiveConfig.model_validate(cfg.model_dump() | {"source_mode": request.source_mode})
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(root / "var/browser"))
    from reviewlens.marketplaces.live.dom_pool import (
        analyze_dom_request,
        use_dom,
    )

    if use_dom(cfg, sku, request.value) or (
        request.all_reviews and sku is not None and cfg.browser_enabled and cfg.source_mode != "http"
    ):
        return await analyze_dom_request(
            root,
            request,
            settings,
            cfg,
            market,
            sku,
            progress,
            challenge_budget,
            absa_runtime=absa_runtime,
        )
    cache_mode = settings.cache.default_mode
    offline = cache_mode in (CacheMode.OFFLINE, CacheMode.REANALYZE)
    use_cache = cache_mode != CacheMode.REFRESH
    source_key = cfg.model_dump(mode="json")
    source_key["adapter_version"] = "live-v1"
    discovery_path = cache_path(root, "discovery", [market.value, sku, value, request.card_limit, source_key])
    product_adapter = TypeAdapter(tuple[Product, ...])
    products = cached(discovery_path, product_adapter, settings.cache.discovery_ttl_hours, offline) if use_cache else None
    transport = Transport(cfg, market, progress, challenge_budget, root=root)
    source = Storefront(transport)
    pages = settings.collection.pagination.max_pages_per_scope
    cards = []
    errors = []
    collection_seconds = 0.0
    analysis_seconds = 0.0
    absa = AbsaService(root, absa_runtime)
    embeddings = EmbeddingService(root, settings, checkpoint=lambda: progress("Семантический анализ…")) if settings.semantic.enabled else None
    try:
        transport.trace("analysis_started", sku=sku, card_limit=request.card_limit, review_limit=request.review_limit)
        recovered = None
        if products is None:
            if offline:
                raise LiveError("Offline: нет сохранённой выдачи для этого запроса")
            progress("Поиск товаров…")
            try:
                products = await source.discover(sku, value, request.card_limit, pages)
            except AccessDenied as exc:
                if sku is None:
                    raise
                recovered = recover_cached_batch(root, market, sku, None if request.all_reviews else request.review_limit, source_key)
                if recovered is None:
                    raise
                products = (recovered.product,)
                errors.append(f"SKU {sku}: {exc}; использована сохранённая выборка")
                transport.trace("access_denied_cache_recovered", sku=sku, count=len(recovered.reviews))
            else:
                write_cache(discovery_path, product_adapter.dump_json(products).decode())
        else:
            progress("Поиск: локальный кэш")
        for index, product in enumerate(products, 1):
            collection_start = time.perf_counter()
            transport.trace("card_started", sku=product.sku, index=index, count=len(products))
            progress(f"Карточка {index}/{len(products)}…")
            key = [market.value, product.sku, None if request.all_reviews else request.review_limit, source_key]
            path = cache_path(root, "reviews", key)
            adapter = TypeAdapter(Batch)
            batch = recovered if recovered is not None else (
                cached(path, adapter, settings.cache.reviews_ttl_hours, offline) if use_cache else None)
            if batch is not None and (batch.product.marketplace != market or batch.product.sku != product.sku):
                raise LiveError("Некорректная принадлежность локального кэша")
            if recovered is None and batch is not None and not offline and (
                request.all_reviews or batch.stop_reason not in ("requested_limit", "source_coverage_unknown")
            ):
                batch = None
            if batch is None:
                if offline:
                    errors.append(f"SKU {product.sku}: отсутствует локальная выборка")
                    collection_seconds += time.perf_counter() - collection_start
                    continue
                try:
                    detail = product if (market.value == "wb" and (product.pool is not None or product.feedback_path is not None)) else await source.detail(product.sku, product.path)
                    async def save(current, cache_path: Path = path):
                        # Commit before publishing a cache entry.
                        await save_batch(root, current, settings.app.normalization_version)
                        write_cache(cache_path, current.model_dump_json())
                    transport.trace("reviews_started", sku=detail.sku, pool=detail.pool)
                    batch = await source.collect(detail, None if request.all_reviews else request.review_limit, pages, save)
                    transport.trace("reviews_finished", sku=detail.sku, count=len(batch.reviews), reason=batch.stop_reason)
                except LiveError as exc:
                    transport.trace("card_stopped", sku=product.sku, error=type(exc).__name__)
                    errors.append(f"SKU {product.sku}: {exc}")
                    # On a denial, use only a previously saved sample for this SKU.
                    # No new requests are sent after the refusal.
                    if isinstance(exc, AccessDenied):
                        batch = recover_cached_batch(root, market, product.sku, None if request.all_reviews else request.review_limit, source_key)
                        if batch is not None:
                            errors[-1] += "; использована сохранённая выборка"
                            transport.trace("access_denied_cache_recovered", sku=product.sku, count=len(batch.reviews))
                    if batch is None:
                        collection_seconds += time.perf_counter() - collection_start
                        break
            else:
                transport.trace("review_cache_hit", sku=product.sku, count=len(batch.reviews))
                progress("Отзывы: локальный кэш")
            card_collection_seconds = time.perf_counter() - collection_start
            collection_seconds += card_collection_seconds
            analysis_start = time.perf_counter()
            card, variants = entities(batch.product)
            revisions = tuple(revision for _, revision in normalized(batch, card, variants, settings.app.normalization_version))
            progress("Анализ подтверждённых отзывов артикула…")
            # This collection has no confirmed chronological coverage, so temporal features stay unavailable.
            evidence = {}
            result = await asyncio.to_thread(analyze_card, card, variants, revisions, scoring_settings(settings, len(revisions), request.all_reviews),
                                             exhausted=request.all_reviews and batch.exhausted, min_reviews=limits.default_min_reviews,
                                             embeddings=embeddings, evidence=evidence)
            decisions = {}
            content = await analyze_model_content(absa, revisions, progress=progress, evidence=evidence, decisions=decisions)
            temporal = await asyncio.to_thread(observed_temporal, card, variants, revisions, settings,
                                               requested=request.all_reviews, complete=batch.exhausted and all(r.published_at is not None for r in revisions), evidence=evidence)
            card_analysis_seconds = time.perf_counter() - analysis_start
            analysis_seconds += card_analysis_seconds
            cards.append(CardView(card.title, len(revisions), len(variants), batch.exhausted, result,
                                  source=batch.transport, stop_reason=batch.stop_reason,
                                  source_pool=batch.product.pool, source_total=batch.product.total,
                                  unattributed=batch.unattributed, other_sku=batch.other_sku,
                                  collected_at=batch.collected_at.isoformat(),
                                  captcha_presentations=batch.captcha_presentations,
                                  content_metrics=content, review_evidence=evidence, product_sku=batch.product.sku,
                                  review_model_decisions=decisions,
                                  all_reviews=request.all_reviews,
                                  temporal_observations=temporal,
                                  dated_reviews=sum(r.published_at is not None for r in revisions),
                                  photo_known=sum(r.has_photo is not None for r in revisions),
                                  short_text_max_tokens=settings.analysis.short_text_max_tokens,
                                  target_sample_size=settings.scoring.target_sample_size,
                                  image_online=not offline,
                                  product_metadata={k: v for k, v in {"title": batch.product.title, "image_url": batch.product.image_url, "price": batch.product.price, "variant": batch.product.variant}.items() if v},
                                  collection_seconds=card_collection_seconds,
                                  analysis_seconds=card_analysis_seconds))
            if batch.stop_reason == "access_denied_cached":
                break
            if batch.stop_reason in ("AccessDenied", "RateLimited", "TemporaryFailure", "ContractError"):
                errors.append(f"SKU {product.sku}: {batch.stop_reason}")
                break
        if errors and not cards:
            raise LiveError(errors[0])
        transport.trace("analysis_finished", count=len(cards), error_count=len(errors))
        return DesktopResult(market, settings.app.algorithm_version, tuple(cards), source="live",
                             collection_seconds=collection_seconds, analysis_seconds=analysis_seconds,
                             warning="; ".join(errors),
                             partial=bool(errors) or not cards or any(
                                 not collection_complete(
                                     count=c.reviews, limit=request.review_limit,
                                     all_reviews=request.all_reviews, exhausted=c.exhausted,
                                     reason=c.stop_reason,
                                 ) for c in cards
                             ))
    except Exception as exc:
        transport.trace("operation_stopped", error=type(exc).__name__)
        raise
    finally:
        await transport.close()
