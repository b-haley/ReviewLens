"""DOM review pools with bounded scrolling and local observations."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import yaml
from bs4 import BeautifulSoup

from reviewlens.analysis.absa import AbsaService
from reviewlens.analysis.observed_temporal import observed_temporal, scoring_settings
from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import CacheMode, IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.live.completion import collection_complete
from reviewlens.marketplaces.live.contracts import (
    ContractError,
    LiveError,
    product_path,
    wb_feedback_path,
)
from reviewlens.marketplaces.live.observations import (
    product_metadata,
    visible_day,
)
from reviewlens.marketplaces.live.transport import Transport, allowed_url
from reviewlens.marketplaces.live.wb_fast import (
    MEDIA_URL,
    STOP_JS,
    IncrementalRows,
    NetworkObserver,
    challenge_visible_title,
    larger_cache,
    scroll_wait,
    skip_attachment,
)
from reviewlens.marketplaces.live.wb_variants import ACTIVE, SWATCH, selector
from reviewlens.marketplaces.live.wb_visible import ITEM, parse_visible_html
from reviewlens.scoring.statistical import analyze_card
from reviewlens.storage.live import write_cache
from reviewlens.ui.content_metrics import analyze_model_content

ALL_FILTER = (
    '[class*="feedbacksColorsItem--"]'
    '[class*="isAll--"]'
)

ACTIVE_FILTER = ALL_FILTER + '[class*="isActive--"]'

DEFAULTS = {
    "step_pixels": 800,
    "interval_seconds": 1.5,
    "max_iterations": 200,
    "max_stagnant_iterations": 5,
    "max_seconds": 180,
    "max_reviews": 1000,
    "max_html_bytes": 16000000,
}


def load_dom_config(root):
    path = root / "config" / "dom_pool.yaml"

    if not path.exists():
        return DEFAULTS.copy()

    supplied = yaml.safe_load(
        path.read_text(encoding="utf-8-sig")
    )

    if not isinstance(supplied, dict):
        raise LiveError('Некорректный dom_pool.yaml')

    if set(supplied) - set(DEFAULTS):
        raise LiveError('Неизвестные параметры dom_pool.yaml')

    cfg = DEFAULTS | supplied

    for key, value in cfg.items():
        if isinstance(value, bool):
            raise LiveError(f"РќРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ РїР°СЂР°РјРµС‚СЂ: {key}")
        if not isinstance(value, (int, float)) or value <= 0:
            raise LiveError(f"РќРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ РїР°СЂР°РјРµС‚СЂ: {key}")

    for key in (
        "step_pixels",
        "max_iterations",
        "max_stagnant_iterations",
        "max_reviews",
        "max_html_bytes",
    ):
        if not isinstance(cfg[key], int):
            raise LiveError(f"РћР¶РёРґР°РµС‚СЃСЏ С†РµР»РѕРµ С‡РёСЃР»Рѕ: {key}")

    if cfg["max_reviews"] > 1000:
        raise LiveError('DOM-парсер ограничен 1000 отзывами')

    if cfg["interval_seconds"] < 1:
        raise LiveError("РРЅС‚РµСЂРІР°Р» РїСЂРѕРєСЂСѓС‚РєРё РґРѕР»Р¶РµРЅ Р±С‹С‚СЊ РЅРµ РјРµРЅРµРµ СЃРµРєСѓРЅРґС‹")

    if cfg["max_iterations"] > 200:
        raise LiveError('Слишком большой лимит прокрутки')

    return cfg


def use_dom(cfg, sku, value):
    if sku is None or cfg.source_mode == "http":
        return False

    return value.startswith("https://") or cfg.source_mode == "browser"


def storefront_url(market, sku, value):
    return f"https://www.wildberries.ru/catalog/{sku}/feedbacks"


def same_product(url, market, sku):
    parts = urlsplit(url)
    return (parts.scheme == "https"
            and parts.hostname in {"www.wildberries.ru", "wildberries.ru"}
            and parts.path.rstrip("/") == f"/catalog/{sku}/feedbacks")


def parse_wb(html, sku):
    soup = BeautifulSoup(html, "html.parser")
    all_filter = soup.select_one(ALL_FILTER)
    active = soup.select_one(ACTIVE_FILTER)

    if all_filter is not None and active is None:
        raise ContractError('WB: фильтр «Все» не выбран')

    scope = "wb_all" if active is not None else "wb_page_pool"

    result = parse_visible_html(html, page_sku=sku)
    rows = []

    for row in result["reviews"]:
        clean = dict(row)

        # These values are not required for a WB pool observation.
        clean.pop("review_id", None)
        clean.pop("review_sku", None)
        clean.pop("position", None)
        clean.pop("seller_reply_present", None)

        # No customer identity is retained.
        clean.pop("author", None)
        clean.pop("author_key", None)

        if clean.get("rating") is not None or clean.get("text"):
            rows.append(clean)

    return rows, scope, {
        "visible_cards": result["count"],
        "all_filter_active": active is not None,
    }


def dict_value(value):
    return value if isinstance(value, dict) else {}






def parse_page(html, market, sku):
    return parse_wb(html, sku)


def merge_prefix(previous, current):
    """Append-only observations; allow photo metadata to become more precise."""
    if len(current) < len(previous):
        return None
    merged = []
    for old, new in zip(previous, current[:len(previous)], strict=True):
        old_identity = {key: value for key, value in old.items() if key != "has_photo"}
        new_identity = {key: value for key, value in new.items() if key != "has_photo"}
        if old_identity != new_identity:
            return None
        item = dict(new)
        if old.get("has_photo") is True or (new.get("has_photo") is None and old.get("has_photo") is not None):
            item["has_photo"] = old["has_photo"]
        merged.append(item)
    return merged + current[len(previous):]


async def select_wb_all(page):
    selector = page.locator(ALL_FILTER)
    count = await selector.count()

    if count > 1:
        raise ContractError('WB: неоднозначный фильтр цветов')

    if count == 0:
        return

    classes = await selector.get_attribute("class") or ""

    if "isActive--" not in classes:
        await selector.click(timeout=5000)
        await page.locator(ACTIVE_FILTER).wait_for(
            state="visible",
            timeout=5000,
        )


async def collect_rendered(page, transport, market, sku, limit, cfg, network=None, *, variant_sku=None):
    from playwright.async_api import Error as PlaywrightError

    rows = []
    info = {}
    scope = None
    blocked = []
    reason = "iteration_limit"
    stagnant = 0
    last_position = None
    deadline = time.monotonic() + cfg["max_seconds"]

    def response_handler(response):
        if (
            response.status in (401, 403, 407, 429, 451, 498)
            and response.request.resource_type
            in ("document", "xhr", "fetch")
            and (allowed_url(response.url, market) or (network is not None and network.is_candidate(response)))
        ):
            blocked.append(response.status)
            retry_header = response.headers.get("retry-after") if response.status in (429, 498) else None
            if response.status == 429:
                transport.rate_limit(retry_header)
            else:
                transport.deny(response.status, response.url, reason="dom_access_restricted",
                               retry_header=retry_header)

            transport.trace(
                "dom_access_restricted",
                status=response.status,
                path=urlsplit(response.url).path,
            )

    metadata = {}
    metadata_read = False
    fast = IncrementalRows() if variant_sku is None else IncrementalRows(require_all=False)
    media_routed = False
    title = f"{market.value} {sku}"
    page.on("response", response_handler)

    try:
        if page.is_closed() or not same_product(page.url, market, sku):
            raise ContractError('DOM: страница другого товара')

        title = await page.title() or title
        if blocked:
            reason = f"http_{blocked[-1]}"
        else:
            if challenge_visible_title(await page.title()) or await page.locator('iframe[src*="captcha"]:visible').count():
                raise ContractError('WB: verification page; collection stopped')
            if variant_sku is None:
                await select_wb_all(page)
            await page.route(MEDIA_URL, skip_attachment)
            media_routed = True

        for step in range(cfg["max_iterations"]):
            if blocked:
                reason = f"http_{blocked[-1]}"
                break

            if time.monotonic() >= deadline:
                reason = "time_limit"
                break

            if page.is_closed():
                reason = "browser_closed"
                break

            if not same_product(page.url, market, sku):
                reason = "different_product"
                break

            tick = time.perf_counter()
            if challenge_visible_title(await page.title()) or await page.locator('iframe[src*="captcha"]:visible').count():
                reason = "challenge_detected"
                break
            if not metadata_read:
                metadata_read = True
                html = await page.content()
                if len(html.encode("utf-8")) <= cfg["max_html_bytes"]:
                    metadata = await asyncio.to_thread(product_metadata, html, sku)
                transport.trace("wb_metadata_read", bytes=len(html.encode("utf-8")),
                                elapsed_ms=round((time.perf_counter() - tick) * 1000))
                tick = time.perf_counter()
            variant_filter = selector(variant_sku) + ACTIVE if variant_sku is not None else None
            if variant_filter and await page.locator(variant_filter).count() != 1:
                reason = "scope_changed"
                break
            current, current_scope, info = await asyncio.wait_for(fast.read(page), timeout=5)
            if variant_filter and await page.locator(variant_filter).count() != 1:
                reason = "scope_changed"
                break
            extract_ms = round((time.perf_counter() - tick) * 1000)
            merge_started = time.perf_counter()

            if blocked:
                reason = f"http_{blocked[-1]}"
                break

            if scope is not None and current_scope != scope:
                reason = "scope_changed"
                break

            scope = current_scope

            merged = merge_prefix(rows, current)

            if merged is None:
                reason = "list_changed"
                break

            new_count = len(merged) - len(rows)
            rows = merged[:limit]

            transport.trace(
                "dom_scroll_iteration",
                iteration=step + 1,
                count=len(rows),
                new_count=new_count,
                scope=scope,
                diagnostics=info,
                extract_ms=extract_ms,
                merge_ms=round((time.perf_counter() - merge_started) * 1000),
            )

            transport.progress(
                f"DOM: получено {len(rows)} отзывов" if limit is None
                else f"DOM: получено {len(rows)}/{limit} отзывов"
            )

            if limit is not None and (len(rows) >= limit):
                reason = "requested_limit"
                break

            position = await page.evaluate("window.scrollY")

            if new_count > 0:
                stagnant = 0
            elif fast is not None or position == last_position:
                stagnant += 1

            last_position = position

            if stagnant >= cfg["max_stagnant_iterations"]:
                reason = "no_growth" if rows else "contract_unconfirmed"
                break

            if blocked:
                reason = f"http_{blocked[-1]}"
                break

            _, scroll_ms, wait_ms = await scroll_wait(page, cfg, fast.count, transport.cfg.min_interval_seconds)
            transport.trace("wb_scroll_wait", iteration=step + 1, scroll_ms=scroll_ms, wait_ms=wait_ms)

    except (PlaywrightError, ContractError, TimeoutError) as exc:
        if not rows:
            raise
        reason = f"http_{blocked[-1]}" if blocked else (
            "contract_unconfirmed" if isinstance(exc, ContractError) else "browser_error"
        )
    finally:
        page.remove_listener("response", response_handler)
        if fast is not None and not page.is_closed():
            try:
                await page.evaluate(STOP_JS)
                if media_routed:
                    await page.unroute(MEDIA_URL, skip_attachment)
            except PlaywrightError:
                pass

    if network is not None and fast is not None and not blocked and reason not in ("challenge_detected", "list_changed", "scope_changed", "contract_unconfirmed", "browser_error"):
        network.enrich(rows, fast.ids)
    if blocked:
        reason = f"http_{blocked[-1]}"
    return {
        "schema_version": 1,
        "marketplace": market.value,
        "page_sku": sku,
        "scope": scope,
        "title": metadata.get("title") or title or f"{market.value} {sku}",
        "product_metadata": metadata,
        "observation_version": 4,
        "sort_policy": "page_default",
        "observed_at": datetime.now(UTC).isoformat(),
        "coverage_confirmed": False,
        "stop_reason": reason,
        "count": len(rows),
        "diagnostics": info,
        "reviews": rows,
    }



def save_snapshot(root, snapshot):
    folder = root / "var" / "diagnostics" / "dom-pools"
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / (
        f"{snapshot['marketplace']}-"
        f"{snapshot['page_sku']}-"
        f"{uuid4().hex}.json"
    )

    with path.open("x", encoding="utf-8") as stream:
        json.dump(
            snapshot,
            stream,
            ensure_ascii=False,
            indent=2,
        )

    return path


async def collect_pool(
    root,
    cfg,
    market,
    sku,
    value,
    limit,
    progress,
    challenge_budget=None,
    *, prepare=None, visible=None,
):
    dom_cfg = load_dom_config(root)

    if limit is not None and limit < 1:
        raise LiveError('Лимит DOM-сбора должен быть положительным')
    requested_limit = limit
    if limit is not None:
        limit = min(limit, dom_cfg['max_reviews'])

    if not cfg.browser_enabled:
        raise LiveError('Браузерный транспорт отключён')

    os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH",
        str(root / "var" / "browser"),
    )

    url = storefront_url(market, sku, value)
    entry_url = None
    if wb_feedback_path(value, sku) is None:
        entry_url = "https://www.wildberries.ru" + product_path(market, sku)

    transport = Transport(
        cfg,
        market,
        progress,
        challenge_budget,
        root=root,
    )

    network = NetworkObserver(cfg, transport.trace) if market == Marketplace.WB else None

    async def ready(page):
        # A recovered HTTP 200 can arrive before WB finishes rendering its reviews.
        return (await page.evaluate("document.readyState") in ("interactive", "complete")
                and (await page.locator(ITEM).first.is_visible()
                     or (prepare is not None and await page.locator(SWATCH).first.is_visible())))

    async def fallback(page):
        return await collect_rendered(
            page,
            transport,
            market,
            sku,
            limit,
            dom_cfg,
            network=network,
        )

    async def interactive(page, guard):
        nonlocal requested_limit, limit
        variant, requested_limit = await prepare(page, guard)
        limit = min(requested_limit, dom_cfg['max_reviews']) if requested_limit is not None else None
        guard()
        if not same_product(page.url, market, sku):
            raise ContractError("WB: открыта страница другого товара.")
        snapshot = await collect_rendered(
            page, transport, market, sku, limit, dom_cfg, network=network,
            variant_sku=variant.sku if variant else None,
        )
        snapshot["selected_variant"] = variant.title if variant else "Все"
        snapshot["variant_sku"] = variant.sku if variant else None
        if variant:
            snapshot["product_metadata"] = (snapshot.get("product_metadata") or {}) | {"image_url": variant.image}
        return snapshot

    try:
        snapshot = await transport.browser(
            url,
            lambda _: False,
            entry_url=entry_url,
            dom_fallback=fallback,
            **({"dom_session": interactive} if prepare is not None else {}),
            **({"visible": visible} if visible is not None else {}),
            **({"dom_ready": ready, "wb_observer": network} if network is not None else {}),
        )

        if requested_limit is not None and limit < requested_limit and snapshot.get('stop_reason') == 'requested_limit':
            snapshot['stop_reason'] = 'configured_limit'
        save_started = time.perf_counter()
        path = save_snapshot(root, snapshot)
        transport.trace("dom_snapshot_write", elapsed_ms=round((time.perf_counter() - save_started) * 1000))

        transport.trace(
            "dom_pool_saved",
            count=snapshot["count"],
            scope=snapshot["scope"],
            stop_reason=snapshot["stop_reason"],
            file=path.name,
        )

        return snapshot

    finally:
        await transport.close()


def snapshot_cache(root, market, sku, limit):
    return (
        root
        / "var"
        / "cache"
        / "dom-pools"
        / f"v1-{market.value}-{sku}-{limit}.json"
    )


async def get_snapshot(
    root,
    cfg,
    market,
    sku,
    value,
    limit,
    settings,
    progress,
    challenge_budget=None,
    *, visible=None,
):
    cache = snapshot_cache(root, market, sku, limit)
    mode = settings.cache.default_mode
    offline = mode in (CacheMode.OFFLINE, CacheMode.REANALYZE)
    expected_version = 4

    if (cache.is_file() and mode != CacheMode.REFRESH) and (limit is not None or offline):
        age = time.time() - cache.stat().st_mtime
        ttl = settings.cache.reviews_ttl_hours * 3600

        if offline or age <= ttl:
            try:
                snapshot = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                snapshot = None

            if (
                isinstance(snapshot, dict)
                and snapshot.get("schema_version") == 1
                and (
                    offline or snapshot.get("observation_version") == expected_version
                )
                and snapshot.get("marketplace") == market.value
                and snapshot.get("page_sku") == sku
                and snapshot.get("count", 0) > 0
                and (
                    offline
                    or snapshot.get("stop_reason")
                    in ("requested_limit", "no_growth")
                )
            ):
                if snapshot.get("observation_version") not in (3, 4):
                    # Old negative results may be false negatives. Offline cannot reconstruct media.
                    for row in snapshot.get("reviews", []):
                        if row.get("has_photo") is False:
                            row["has_photo"] = None
                    progress('DOM: старый кэш; отсутствие фото не подтверждено')
                progress('DOM: локальный кэш')
                return snapshot

    if market == Marketplace.WB and limit is not None and mode != CacheMode.REFRESH:
        cached = larger_cache(root, sku, limit, settings.cache.reviews_ttl_hours * 3600, offline=offline)
        if cached is not None:
            progress('DOM: подходящая большая выборка из локального кэша')
            return cached

    if offline:
        raise LiveError('Offline: DOM-выборка отсутствует')

    snapshot = await collect_pool(
        root,
        cfg,
        market,
        sku,
        value,
        limit,
        progress,
        challenge_budget,
        **({"visible": visible} if visible is not None else {}),
    )

    if snapshot["count"]:
        write_cache(
            cache,
            json.dumps(snapshot, ensure_ascii=False),
        )

    return snapshot


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def revision_from_row(row, card, variant, version, observed=None):
    original = row.get("text")

    normalized = (
        " ".join(unicodedata.normalize("NFKC", original).split())
        if original
        else None
    )

    lexical = (
        " ".join(re.findall(r"\w+", normalized.casefold()))
        if normalized
        else None
    )

    published = None

    if isinstance(row.get("published_at"), str):
        try:
            candidate = datetime.fromisoformat(row["published_at"])

            if candidate.tzinfo is not None:
                published = candidate

        except ValueError:
            pass

    if published is None and observed is not None:
        published = visible_day(row.get("date_display"), observed)

    return ReviewRevision(
        review_id=uuid4(),
        revision_number=1,
        card_id_at_collection=card.id,
        content_hash=digest(
            json.dumps(row, ensure_ascii=False, sort_keys=True)
        ),
        normalization_version=version,
        variant_id_at_collection=variant.id,
        rating=row.get("rating"),
        text_original=original,
        text_normalized=normalized,
        text_lexical=lexical,
        text_hash=digest(normalized) if normalized else None,
        author_key=None,
        published_at=published,
        has_photo=row.get("has_photo"),
        has_video=row.get("has_video"),
    )


async def analyze_dom_request(
    root,
    request,
    settings,
    cfg,
    market,
    sku,
    progress,
    challenge_budget=None,
    *, absa_runtime=None,
):
    collection_start = time.perf_counter()
    snapshot = await get_snapshot(
        root,
        cfg,
        market,
        sku,
        request.value,
        (None if request.all_reviews else request.review_limit),
        settings,
        progress,
        challenge_budget,
        **({"visible": lambda: False} if not request.show_browser else {}),
    )
    return await analyze_dom_snapshot(root, request, settings, market, sku, progress,
                                      snapshot, time.perf_counter() - collection_start, absa_runtime=absa_runtime)


async def analyze_dom_snapshot(root, request, settings, market, sku, progress, snapshot, collection_seconds, *, absa_runtime=None):
    from reviewlens.ui.service import CardView, DesktopResult

    absa = AbsaService(root, absa_runtime)
    analysis_start = time.perf_counter()
    if not snapshot["count"]:
        raise ContractError(
            'DOM: обычные отзывы не распознаны. '
            "См. var/diagnostics/dom-pools/"
        )

    selected_variant = snapshot.get("selected_variant", "Все")
    group_name = selected_variant if snapshot.get("variant_sku") else 'Общий пул отзывов WB'

    card = Card(
        CardIdentity(
            market,
            f"dom:pool:{market.value}:{snapshot.get('variant_sku') or sku}",
        ),
        snapshot["title"] + " — " + group_name,
        storefront_url(market, sku, request.value),
        identity_kind=IdentityKind.PROVISIONAL,
    )

    # Logical grouping object, not an actual marketplace SKU.
    variant = Variant(
        marketplace=market,
        external_variant_id=f"dom:group:{market.value}:{sku}",
        card_id=card.id,
        title=group_name,
        brand='Пул карточки',
        model_name=group_name,
    )

    revisions = tuple(
        revision_from_row(
            row,
            card,
            variant,
            settings.app.normalization_version,
            datetime.fromisoformat(snapshot["observed_at"]),
        )
        for row in snapshot["reviews"]
    )

    embeddings = (
        EmbeddingService(
            root,
            settings,
            checkpoint=lambda: progress('Семантический анализ…'),
        )
        if settings.semantic.enabled
        else None
    )

    progress('Анализ DOM-выборки…')

    evidence = {}
    result = await asyncio.to_thread(
        analyze_card,
        card,
        (variant,),
        revisions,
        scoring_settings(settings, len(revisions), request.all_reviews),
        exhausted=False,
        min_reviews=settings.collection.limits.default_min_reviews,
        embeddings=embeddings, evidence=evidence,
    )

    decisions = {}
    content = await analyze_model_content(absa, revisions, progress=progress, evidence=evidence, decisions=decisions)
    temporal = await asyncio.to_thread(observed_temporal, card, (variant,), revisions, settings,
                                       requested=request.all_reviews, complete=False, evidence=evidence)
    analysis_seconds = time.perf_counter() - analysis_start
    view = CardView(
        card.title,
        len(revisions),
        1,
        False,
        result,
        source="playwright-dom",
        stop_reason=snapshot["stop_reason"],
        collected_at=snapshot["observed_at"],
        content_metrics=content, review_evidence=evidence, product_sku=snapshot.get("variant_sku") or sku,
        review_model_decisions=decisions,
        all_reviews=request.all_reviews,
        temporal_observations=temporal,
        dated_reviews=sum(r.published_at is not None for r in revisions),
        photo_known=sum(r.has_photo is not None for r in revisions),
        short_text_max_tokens=settings.analysis.short_text_max_tokens,
        target_sample_size=settings.scoring.target_sample_size,
        image_online=settings.cache.default_mode not in (CacheMode.OFFLINE, CacheMode.REANALYZE),
        product_metadata=snapshot.get("product_metadata") or {"title": snapshot["title"]},
        collection_seconds=collection_seconds,
        analysis_seconds=analysis_seconds,
        selected_variant=selected_variant,
        selected_variant_sku=snapshot.get("variant_sku"),
    )

    warning = (
        'DOM-выборка; полнота не подтверждена. '
        'Одна логическая группа, а не один физический вариант. '
        'Недоступные признаки исключены из анализа.'
    )

    return DesktopResult(
        market,
        settings.app.algorithm_version,
        (view,),
        source="live",
        warning=warning,
        partial=not collection_complete(
            count=len(revisions), limit=request.review_limit, all_reviews=request.all_reviews,
            exhausted=snapshot.get("coverage_confirmed") is True,
            reason=snapshot["stop_reason"],
        ),
        collection_seconds=collection_seconds,
        analysis_seconds=analysis_seconds,
    )


async def probe_dom(root, cfg, market, sku, value, limit, settings):
    if not 1 <= limit <= settings.collection.limits.max_reviews:
        raise LiveError('Некорректный лимит отзывов')

    snapshot = await get_snapshot(
        root,
        cfg,
        market,
        sku,
        value,
        limit,
        settings,
        print,
    )

    summary = {
        key: item
        for key, item in snapshot.items()
        if key != "reviews"
    }

    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if not snapshot["count"]:
        raise ContractError(
            'DOM: обычные отзывы не распознаны; '
            'диагностический снимок сохранён'
        )

    print("LIVE DOM PROBE OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=("wb",), required=True)
    parser.add_argument("--sku", type=int, required=True)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())

    args = parser.parse_args()
    cfg = load_dom_config(args.root)

    if args.html.stat().st_size > cfg["max_html_bytes"]:
        parser.error("HTML exceeds configured size limit")

    html = args.html.read_text(encoding="utf-8-sig")

    rows, scope, diagnostics = parse_page(
        html,
        Marketplace(args.market),
        args.sku,
    )

    snapshot = {
        "schema_version": 1,
        "marketplace": args.market,
        "page_sku": args.sku,
        "scope": scope,
        "observed_at": datetime.now(UTC).isoformat(),
        "coverage_confirmed": False,
        "stop_reason": "offline_html",
        "count": len(rows),
        "diagnostics": diagnostics,
        "reviews": rows,
    }

    path = save_snapshot(args.root.resolve(), snapshot)

    print(json.dumps({
        "count": len(rows),
        "scope": scope,
        "diagnostics": diagnostics,
        "snapshot": str(path),
    }, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
