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
from pydantic import ValidationError

from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import CacheMode, IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.live.contracts import (
    ContractError,
    LiveError,
    ozon_reviews,
)
from reviewlens.marketplaces.live.transport import Transport, allowed_url
from reviewlens.marketplaces.live.wb_visible import ITEM, parse_visible_html
from reviewlens.scoring.statistical import analyze_card
from reviewlens.storage.live import write_cache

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
        raise LiveError("РќРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ dom_pool.yaml")

    if set(supplied) - set(DEFAULTS):
        raise LiveError("РќРµРёР·РІРµСЃС‚РЅС‹Рµ РїР°СЂР°РјРµС‚СЂС‹ dom_pool.yaml")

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
        raise LiveError("DOM-РїР°СЂСЃРµСЂ РѕРіСЂР°РЅРёС‡РµРЅ 1000 РѕС‚Р·С‹РІР°РјРё")

    if cfg["interval_seconds"] < 1:
        raise LiveError("РРЅС‚РµСЂРІР°Р» РїСЂРѕРєСЂСѓС‚РєРё РґРѕР»Р¶РµРЅ Р±С‹С‚СЊ РЅРµ РјРµРЅРµРµ СЃРµРєСѓРЅРґС‹")

    if cfg["max_iterations"] > 200:
        raise LiveError("РЎР»РёС€РєРѕРј Р±РѕР»СЊС€РѕР№ Р»РёРјРёС‚ РїСЂРѕРєСЂСѓС‚РєРё")

    return cfg


def use_dom(cfg, sku, value):
    if sku is None or cfg.source_mode == "http":
        return False

    return value.startswith("https://") or cfg.source_mode == "browser"


def storefront_url(market, sku, value):
    if market == Marketplace.WB:
        return f"https://www.wildberries.ru/catalog/{sku}/feedbacks"

    if value.startswith("https://"):
        parts = urlsplit(value)

        if parts.hostname not in {"www.ozon.ru", "ozon.ru"}:
            raise LiveError("РќРµРєРѕСЂСЂРµРєС‚РЅР°СЏ СЃСЃС‹Р»РєР° Ozon")

        path = parts.path

        if not re.fullmatch(
            rf"/product/(?:[^/]+-)?{sku}/?",
            path,
        ):
            raise LiveError("РћР¶РёРґР°РµС‚СЃСЏ РѕСЃРЅРѕРІРЅР°СЏ СЃС‚СЂР°РЅРёС†Р° С‚РѕРІР°СЂР° Ozon")

        return "https://www.ozon.ru" + path

    return f"https://www.ozon.ru/product/{sku}/"


def same_product(url, market, sku):
    parts = urlsplit(url)

    if parts.scheme != "https":
        return False

    if market == Marketplace.WB:
        return (
            parts.hostname in {"www.wildberries.ru", "wildberries.ru"}
            and parts.path.rstrip("/") == f"/catalog/{sku}/feedbacks"
        )

    return (
        parts.hostname in {"www.ozon.ru", "ozon.ru"}
        and bool(
            re.fullmatch(
                rf"/product/(?:[^/]+-)?{sku}/?",
                parts.path,
            )
        )
    )


def parse_wb(html, sku):
    soup = BeautifulSoup(html, "html.parser")
    all_filter = soup.select_one(ALL_FILTER)
    active = soup.select_one(ACTIVE_FILTER)

    if all_filter is not None and active is None:
        raise ContractError("WB: С„РёР»СЊС‚СЂ В«Р’СЃРµВ» РЅРµ РІС‹Р±СЂР°РЅ")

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


def ozon_individual_review(state):
    """Recognize only the observed reviewHeader/reviewBody structure."""

    header = dict_value(state.get("reviewHeader"))
    body = dict_value(state.get("reviewBody"))
    footer = dict_value(state.get("reviewFooter"))

    rating = dict_value(header.get("rating")).get("value")

    content = body.get("content", [])
    texts = [
        item["text"].strip()
        for item in content
        if isinstance(item, dict)
        and isinstance(item.get("text"), str)
        and item["text"].strip()
    ]

    usefulness = dict_value(footer.get("usefulness"))
    useful = dict_value(usefulness.get("useful"))
    vote = dict_value(useful.get("vote"))
    data = dict_value(vote.get("data"))

    if type(rating) is not int or not 1 <= rating <= 5:
        return None

    review_id = data.get("reviewUuid")
    item_id = str(data.get("itemId", ""))

    if not isinstance(review_id, str) or not item_id.isdecimal():
        return None

    return {
        "review_id": review_id,
        "review_sku": int(item_id),
        "rating": rating,
        "text": "\n".join(texts) or None,
        "date_display": dict_value(header.get("date")).get("text"),
        "published_at": None,
        "has_photo": None,
        "has_video": None,
    }


def parse_ozon(html, sku):
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    seen = set()

    pinned = len(soup.select('[data-widget="pinnedReview"]'))

    widgets = sorted({
        str(node.get("data-widget"))
        for node in soup.select("[data-widget]")
        if re.search(
            r"review|comment|opinion|paginat",
            str(node.get("data-widget", "")),
            re.IGNORECASE,
        )
    })

    candidates = 0

    for node in soup.select("[id^='state-'][data-state]"):
        match = re.match(
            r"state-([A-Za-z0-9_]+)-\d+-",
            str(node.get("id", "")),
        )

        if match is None:
            continue

        widget = match.group(1)

        # A pinned review is not an ordinary sample.
        if widget == "pinnedReview":
            continue

        if not re.search(r"review|opinion", widget, re.IGNORECASE):
            continue

        rendered = soup.select(f'[data-widget="{widget}"]')

        if not rendered:
            continue

        try:
            state = json.loads(node["data-state"])
        except (ValueError, TypeError):
            continue

        if not isinstance(state, dict):
            continue

        parsed = []

        # Compatibility with the previously implemented strict parser.
        if widget.startswith("webListReviews") and "reviews" in state:
            try:
                page = ozon_reviews({
                    "widgetStates": {
                        "webListReviews": state
                    }
                })
            except (
                ContractError,
                ValidationError,
                ValueError,
                TypeError,
                KeyError,
            ):
                continue

            for review in page.reviews:
                parsed.append({
                    "review_id": review.id,
                    "review_sku": review.sku,
                    "rating": review.rating,
                    "text": review.text,
                    "published_at": review.published_at.isoformat(),
                    "has_photo": (
                        review.photo_count > 0
                        if review.photo_count is not None
                        else None
                    ),
                })

        elif all(
            key in state
            for key in ("reviewHeader", "reviewBody", "reviewFooter")
        ):
            candidate = ozon_individual_review(state)

            if candidate is not None:
                parsed.append(candidate)

        for row in parsed:
            candidates += 1

            if row["review_sku"] != sku:
                continue

            # For the unverified individual widget structure, require
            # confirmation that its text is present in rendered HTML.
            if not widget.startswith("webListReviews"):
                text = row.get("text")

                if not text:
                    continue

                normalized = " ".join(text.split())

                if not any(
                    normalized in " ".join(
                        element.get_text(" ", strip=True).split()
                    )
                    for element in rendered
                ):
                    continue

            if row["review_id"] in seen:
                continue

            seen.add(row["review_id"])
            rows.append(row)

    return rows, "ozon_verified_sku", {
        "pinned_excluded": pinned,
        "candidate_reviews": candidates,
        "review_widgets": widgets,
        "comments_anchor_present": soup.select_one("#comments") is not None,
    }


def parse_page(html, market, sku):
    if market == Marketplace.WB:
        return parse_wb(html, sku)

    return parse_ozon(html, sku)


def merge_prefix(previous, current):
    """
    Append-only review lists may grow while scrolling.

    Never deduplicate WB rows by review text.
    Stop on ambiguous reordering or virtualization.
    """
    if len(current) < len(previous):
        return None

    if current[:len(previous)] != previous:
        return None

    return current


async def select_wb_all(page):
    selector = page.locator(ALL_FILTER)
    count = await selector.count()

    if count > 1:
        raise ContractError("WB: РЅРµРѕРґРЅРѕР·РЅР°С‡РЅС‹Р№ С„РёР»СЊС‚СЂ С†РІРµС‚РѕРІ")

    if count == 0:
        return

    classes = await selector.get_attribute("class") or ""

    if "isActive--" not in classes:
        await selector.click(timeout=10000)
        await page.locator(ACTIVE_FILTER).wait_for(
            state="visible",
            timeout=10000,
        )


async def collect_rendered(page, transport, market, sku, limit, cfg):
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
            response.status in (403, 429, 498)
            and response.request.resource_type
            in ("document", "xhr", "fetch")
            and allowed_url(response.url, market)
        ):
            blocked.append(response.status)

            transport.trace(
                "dom_access_restricted",
                status=response.status,
                path=urlsplit(response.url).path,
            )

    page.on("response", response_handler)

    try:
        if page.is_closed() or not same_product(page.url, market, sku):
            raise ContractError("DOM: СЃС‚СЂР°РЅРёС†Р° РґСЂСѓРіРѕРіРѕ С‚РѕРІР°СЂР°")

        if market == Marketplace.WB:
            await select_wb_all(page)
        else:
            anchor = page.locator("#comments")

            if await anchor.count() == 1:
                await anchor.evaluate(
                    "(element) => element.scrollIntoView()"
                )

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

            html = await page.content()

            if len(html.encode("utf-8")) > cfg["max_html_bytes"]:
                reason = "html_size_limit"
                break

            current, current_scope, info = await asyncio.to_thread(
                parse_page,
                html,
                market,
                sku,
            )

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
            )

            transport.progress(
            f"DOM: получено {len(rows)}/{limit} отзывов")

            if len(rows) >= limit:
                reason = "requested_limit"
                break

            position = await page.evaluate("window.scrollY")

            if new_count > 0:
                stagnant = 0
            elif position == last_position:
                stagnant += 1

            last_position = position

            if stagnant >= cfg["max_stagnant_iterations"]:
                reason = "no_growth" if rows else "contract_unconfirmed"
                break

            if blocked:
                reason = f"http_{blocked[-1]}"
                break

            # Scroll to the end of the currently loaded WB list.
            if market == Marketplace.WB and rows:
                items = page.locator(ITEM)

                if await items.count():
                    await items.last.scroll_into_view_if_needed(
                        timeout=10000
                    )

            if blocked:
                reason = f"http_{blocked[-1]}"
                break

            await page.evaluate(
                "(pixels) => window.scrollBy(0, pixels)",
                cfg["step_pixels"],
            )

            await asyncio.sleep(cfg["interval_seconds"])

        title = (
            await page.title()
            if not page.is_closed()
            else f"{market.value} {sku}"
        )

        return {
            "schema_version": 1,
            "marketplace": market.value,
            "page_sku": sku,
            "scope": scope,
            "title": title or f"{market.value} {sku}",
            "observed_at": datetime.now(UTC).isoformat(),
            "coverage_confirmed": False,
            "stop_reason": reason,
            "count": len(rows),
            "diagnostics": info,
            "reviews": rows,
        }

    finally:
        page.remove_listener("response", response_handler)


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
):
    dom_cfg = load_dom_config(root)

    if not 1 <= limit <= dom_cfg["max_reviews"]:
        raise LiveError("Р›РёРјРёС‚ DOM-СЃР±РѕСЂР° РІС‹С…РѕРґРёС‚ Р·Р° РїСЂРµРґРµР»С‹ РєРѕРЅС„РёРіСѓСЂР°С†РёРё")

    if not cfg.browser_enabled:
        raise LiveError("Р‘СЂР°СѓР·РµСЂРЅС‹Р№ С‚СЂР°РЅСЃРїРѕСЂС‚ РѕС‚РєР»СЋС‡С‘РЅ")

    os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH",
        str(root / "var" / "browser"),
    )

    url = storefront_url(market, sku, value)

    transport = Transport(
        cfg,
        market,
        progress,
        challenge_budget,
        root=root,
    )

    async def fallback(page):
        return await collect_rendered(
            page,
            transport,
            market,
            sku,
            limit,
            dom_cfg,
        )

    try:
        snapshot = await transport.browser(
            url,
            lambda _: False,
            dom_fallback=fallback,
        )

        path = save_snapshot(root, snapshot)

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
):
    cache = snapshot_cache(root, market, sku, limit)
    mode = settings.cache.default_mode
    offline = mode in (CacheMode.OFFLINE, CacheMode.REANALYZE)

    if cache.is_file() and mode != CacheMode.REFRESH:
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
                and snapshot.get("marketplace") == market.value
                and snapshot.get("page_sku") == sku
                and snapshot.get("count", 0) > 0
                and (
                    offline
                    or snapshot.get("stop_reason")
                    in ("requested_limit", "no_growth")
                )
            ):
                progress("DOM: Р»РѕРєР°Р»СЊРЅС‹Р№ РєСЌС€")
                return snapshot

    if offline:
        raise LiveError("Offline: DOM-РІС‹Р±РѕСЂРєР° РѕС‚СЃСѓС‚СЃС‚РІСѓРµС‚")

    snapshot = await collect_pool(
        root,
        cfg,
        market,
        sku,
        value,
        limit,
        progress,
        challenge_budget,
    )

    if snapshot["count"]:
        write_cache(
            cache,
            json.dumps(snapshot, ensure_ascii=False),
        )

    return snapshot


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def revision_from_row(row, card, variant, version):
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
):
    from reviewlens.ui.service import CardView, DesktopResult

    snapshot = await get_snapshot(
        root,
        cfg,
        market,
        sku,
        request.value,
        request.review_limit,
        settings,
        progress,
        challenge_budget,
    )

    if not snapshot["count"]:
        raise ContractError(
            "DOM: РѕР±С‹С‡РЅС‹Рµ РѕС‚Р·С‹РІС‹ РЅРµ СЂР°СЃРїРѕР·РЅР°РЅС‹. "
            "РЎРј. var/diagnostics/dom-pools/"
        )

    group_name = (
        "РћР±С‰РёР№ РїСѓР» РѕС‚Р·С‹РІРѕРІ WB"
        if market == Marketplace.WB
        else "РџРѕРґС‚РІРµСЂР¶РґС‘РЅРЅС‹Р№ РІР°СЂРёР°РЅС‚ Ozon"
    )

    card = Card(
        CardIdentity(
            market,
            f"dom:pool:{market.value}:{sku}",
        ),
        snapshot["title"] + " вЂ” " + group_name,
        storefront_url(market, sku, request.value),
        identity_kind=IdentityKind.PROVISIONAL,
    )

    # Logical grouping object, not an actual marketplace SKU.
    variant = Variant(
        marketplace=market,
        external_variant_id=f"dom:group:{market.value}:{sku}",
        card_id=card.id,
        title=group_name,
        brand="РџСѓР» РєР°СЂС‚РѕС‡РєРё",
        model_name=group_name,
    )

    revisions = tuple(
        revision_from_row(
            row,
            card,
            variant,
            settings.app.normalization_version,
        )
        for row in snapshot["reviews"]
    )

    embeddings = (
        EmbeddingService(
            root,
            settings,
            checkpoint=lambda: progress("РЎРµРјР°РЅС‚РёС‡РµСЃРєРёР№ Р°РЅР°Р»РёР·вЂ¦"),
        )
        if settings.semantic.enabled
        else None
    )

    progress("РђРЅР°Р»РёР· DOM-РІС‹Р±РѕСЂРєРёвЂ¦")

    result = await asyncio.to_thread(
        analyze_card,
        card,
        (variant,),
        revisions,
        settings,
        exhausted=False,
        min_reviews=settings.collection.limits.default_min_reviews,
        embeddings=embeddings,
    )

    view = CardView(
        card.title,
        len(revisions),
        1,
        False,
        result,
        source="playwright-dom",
        stop_reason=snapshot["stop_reason"],
        collected_at=snapshot["observed_at"],
    )

    warning = (
        "DOM-РІС‹Р±РѕСЂРєР°; РїРѕР»РЅРѕС‚Р° РЅРµ РїРѕРґС‚РІРµСЂР¶РґРµРЅР°. "
        "РћРґРЅР° Р»РѕРіРёС‡РµСЃРєР°СЏ РіСЂСѓРїРїР°, Р° РЅРµ РѕРґРёРЅ С„РёР·РёС‡РµСЃРєРёР№ РІР°СЂРёР°РЅС‚. "
        "РќРµРґРѕСЃС‚СѓРїРЅС‹Рµ РїСЂРёР·РЅР°РєРё РёСЃРєР»СЋС‡РµРЅС‹ РёР· Р°РЅР°Р»РёР·Р°."
    )

    return DesktopResult(
        market,
        settings.app.algorithm_version,
        (view,),
        source="live",
        warning=warning,
        partial=True,
    )


async def probe_dom(root, cfg, market, sku, value, limit, settings):
    if not 1 <= limit <= settings.collection.limits.max_reviews:
        raise LiveError("РќРµРєРѕСЂСЂРµРєС‚РЅС‹Р№ Р»РёРјРёС‚ РѕС‚Р·С‹РІРѕРІ")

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
            "DOM: РѕР±С‹С‡РЅС‹Рµ РѕС‚Р·С‹РІС‹ РЅРµ СЂР°СЃРїРѕР·РЅР°РЅС‹; "
            "РґРёР°РіРЅРѕСЃС‚РёС‡РµСЃРєРёР№ СЃРЅРёРјРѕРє СЃРѕС…СЂР°РЅС‘РЅ"
        )

    print("LIVE DOM PROBE OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=("wb", "ozon"), required=True)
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

# ReviewLens stage 10.7
