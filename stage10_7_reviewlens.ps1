[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$Preview,
    [switch]$SkipChecks
)

$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$python = Join-Path $Root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    throw 'Project .venv not found.'
}

& $python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'

if ($LASTEXITCODE -ne 0) {
    throw 'Python 3.12 required.'
}

$previewFlag = if ($Preview) { '1' } else { '0' }

$installer = @'
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(sys.argv[1]).resolve()
PREVIEW = sys.argv[2] == "1"
MARK = "# ReviewLens stage 10.7"
BASE = "src/reviewlens/marketplaces/live/"
changes = {}

MODULE = r'''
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
from reviewlens.config.loader import load_settings
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import CacheMode, IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.live.contracts import ContractError, LiveError, ozon_reviews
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
        raise LiveError("Некорректный dom_pool.yaml")

    if set(supplied) - set(DEFAULTS):
        raise LiveError("Неизвестные параметры dom_pool.yaml")

    cfg = DEFAULTS | supplied

    for key, value in cfg.items():
        if isinstance(value, bool):
            raise LiveError(f"Некорректный параметр: {key}")
        if not isinstance(value, (int, float)) or value <= 0:
            raise LiveError(f"Некорректный параметр: {key}")

    for key in (
        "step_pixels",
        "max_iterations",
        "max_stagnant_iterations",
        "max_reviews",
        "max_html_bytes",
    ):
        if not isinstance(cfg[key], int):
            raise LiveError(f"Ожидается целое число: {key}")

    if cfg["max_reviews"] > 1000:
        raise LiveError("DOM-парсер ограничен 1000 отзывами")

    if cfg["interval_seconds"] < 1:
        raise LiveError("Интервал прокрутки должен быть не менее секунды")

    if cfg["max_iterations"] > 200:
        raise LiveError("Слишком большой лимит прокрутки")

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
            raise LiveError("Некорректная ссылка Ozon")

        path = parts.path

        if not re.fullmatch(
            rf"/product/(?:[^/]+-)?{sku}/?",
            path,
        ):
            raise LiveError("Ожидается основная страница товара Ozon")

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
        raise ContractError("WB: фильтр «Все» не выбран")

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
            re.I,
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

        if not re.search(r"review|opinion", widget, re.I):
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
        raise ContractError("WB: неоднозначный фильтр цветов")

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
            raise ContractError("DOM: страница другого товара")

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
                f"DOM: получено {len(rows)}/{limit} отзывов"
            )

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
        raise LiveError("Лимит DOM-сбора выходит за пределы конфигурации")

    if not cfg.browser_enabled:
        raise LiveError("Браузерный транспорт отключён")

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
                progress("DOM: локальный кэш")
                return snapshot

    if offline:
        raise LiveError("Offline: DOM-выборка отсутствует")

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
            "DOM: обычные отзывы не распознаны. "
            "См. var/diagnostics/dom-pools/"
        )

    group_name = (
        "Общий пул отзывов WB"
        if market == Marketplace.WB
        else "Подтверждённый вариант Ozon"
    )

    card = Card(
        CardIdentity(
            market,
            f"dom:pool:{market.value}:{sku}",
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
        brand="Пул карточки",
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
            checkpoint=lambda: progress("Семантический анализ…"),
        )
        if settings.semantic.enabled
        else None
    )

    progress("Анализ DOM-выборки…")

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
        "DOM-выборка; полнота не подтверждена. "
        "Одна логическая группа, а не один физический вариант. "
        "Недоступные признаки исключены из анализа."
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
        raise LiveError("Некорректный лимит отзывов")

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
            "DOM: обычные отзывы не распознаны; "
            "диагностический снимок сохранён"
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
'''

TESTS = r'''
"""Offline tests for DOM pool observations."""

import json
from html import escape

from reviewlens.marketplaces.live.dom_pool import (
    merge_prefix,
    parse_ozon,
    parse_wb,
)


def test_wb_all_preserves_identical_reviews():
    item = """
    <li data-testid="feedbacks-list-item">
        <span class="stars-line star5"></span>
        <p itemprop="reviewBody">Одинаковый текст отзыва</p>
    </li>
    """

    html = (
        '<div class="feedbacksColorsItem--a '
        'isAll--b isActive--c">Все</div>'
        + item
        + item
    )

    rows, scope, _ = parse_wb(html, 42)

    assert scope == "wb_all"
    assert len(rows) == 2
    assert rows[0]["text"] == rows[1]["text"]
    assert "review_id" not in rows[0]
    assert "review_sku" not in rows[0]
    assert "author_key" not in rows[0]


def test_append_only_collection():
    first = [{"rating": 5, "text": "same"}]
    second = first + first

    assert merge_prefix(first, second) == second
    assert merge_prefix(second, first) is None


def test_ozon_pinned_review_excluded():
    state = {
        "reviewHeader": {"rating": {"value": 5}},
        "reviewBody": {"content": [{"text": "Pinned"}]},
        "reviewFooter": {},
    }

    encoded = escape(json.dumps(state), quote=True)

    html = (
        '<div id="comments"></div>'
        '<div data-widget="pinnedReview">Pinned</div>'
        '<div id="state-pinnedReview-123-default-1" '
        f'data-state="{encoded}"></div>'
    )

    rows, _, info = parse_ozon(html, 42)

    assert rows == []
    assert info["pinned_excluded"] == 1
'''

CONFIG = """# DOM collection settings
step_pixels: 800
interval_seconds: 1.5
max_iterations: 200
max_stagnant_iterations: 5
max_seconds: 180
max_reviews: 1000
max_html_bytes: 16000000
"""


def read(rel):
    path = ROOT / rel

    if not path.is_file():
        raise SystemExit("Required file missing: " + rel)

    return path.read_text(encoding="utf-8-sig")


def schedule(rel, content, new=False):
    path = ROOT / rel

    if path.exists():
        old = read(rel)

        if MARK in old or old == content:
            print("UNCHANGED", rel)
            return

        if new:
            raise SystemExit("Existing file conflict: " + rel)
    else:
        old = None

    if rel.endswith(".py"):
        ast.parse(content, filename=rel)

    changes[rel] = (old, content)


def insert_at_assignment(
    rel,
    function_name,
    variable,
    code,
    after=False,
):
    source = read(rel)

    if MARK in source:
        print("UNCHANGED", rel)
        return

    tree = ast.parse(source)

    functions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == function_name
    ]

    if len(functions) != 1:
        raise SystemExit("Function conflict: " + rel)

    matches = [
        node
        for node in ast.walk(functions[0])
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name)
            and target.id == variable
            for target in node.targets
        )
    ]

    if len(matches) != 1:
        raise SystemExit(
            f"Assignment conflict: {rel}: "
            f"{function_name}.{variable}"
        )

    node = matches[0]
    lines = source.splitlines(keepends=True)
    index = node.end_lineno if after else node.lineno - 1
    indent = " " * node.col_offset

    insertion = "".join(
        indent + line + "\n"
        if line.strip()
        else "\n"
        for line in code.strip("\n").splitlines()
    )

    lines.insert(index, insertion)

    updated = "".join(lines).rstrip() + "\n\n" + MARK + "\n"
    schedule(rel, updated)


required = (
    BASE + "wb_visible.py",
    BASE + "transport.py",
    BASE + "contracts.py",
    BASE + "service.py",
    "src/reviewlens/cli/live.py",
)

for rel in required:
    read(rel)

if "# ReviewLens 10.6:" not in read(BASE + "transport.py"):
    raise SystemExit("Install stage 10.6 first.")

schedule(
    BASE + "dom_pool.py",
    MODULE.strip() + "\n\n" + MARK + "\n",
    new=True,
)

schedule(
    "tests/unit/test_dom_pool.py",
    TESTS.strip() + "\n\n" + MARK + "\n",
    new=True,
)

# Preserve local configuration on repeated installation.
for rel in (
    "config/dom_pool.yaml",
    "config/dom_pool.yaml.example",
):
    if not (ROOT / rel).exists():
        schedule(rel, CONFIG, new=True)

# Allow a structured DOM fallback result.
# Existing string-based fallback behavior remains unchanged.
insert_at_assignment(
    BASE + "transport.py",
    "browser",
    "message",
    """
if isinstance(message, dict):
    return message
""",
    after=True,
)

# Route direct product analysis to DOM collection before HTTP API access.
insert_at_assignment(
    BASE + "service.py",
    "analyze_live",
    "cache_mode",
    """
from reviewlens.marketplaces.live.dom_pool import (
    analyze_dom_request,
    use_dom,
)

if use_dom(cfg, sku, request.value):
    return await analyze_dom_request(
        root,
        request,
        settings,
        cfg,
        market,
        sku,
        progress,
        challenge_budget,
    )
""",
)

# Route the existing --probe command to the same DOM collector.
insert_at_assignment(
    "src/reviewlens/cli/live.py",
    "execute",
    "t",
    """
from reviewlens.marketplaces.live.dom_pool import probe_dom, use_dom

if use_dom(cfg, sku, args.value):
    await probe_dom(
        root,
        cfg,
        market,
        sku,
        args.value,
        args.reviews,
        settings,
    )
    return
""",
)

for ignored in (
    "config/dom_pool.yaml",
    "var/diagnostics/dom-pools/example.json",
    "var/cache/dom-pools/example.json",
    "var/backups/stage10_7-example/file.py",
):
    check = subprocess.run(
        ["git", "check-ignore", "-q", "--", ignored],
        cwd=ROOT,
        check=False,
    )

    if check.returncode != 0:
        raise SystemExit("Path must be ignored by Git: " + ignored)

for rel, (old, _) in changes.items():
    print("WILL CREATE" if old is None else "WILL UPDATE", rel)

if PREVIEW:
    print(f"PREVIEW OK ({len(changes)} files)")
    sys.exit(0)

if not changes:
    print("STAGE 10.7 ALREADY INSTALLED")
    sys.exit(0)

backup = ROOT / "var/backups" / ("stage10_7-" + uuid4().hex)

for rel, (old, _) in changes.items():
    if old is not None:
        dest = backup / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)

print("BACKUP", backup)

written = []

try:
    for rel, (old, content) in changes.items():
        path = ROOT / rel

        if old is None and path.exists():
            raise SystemExit("File appeared during install: " + rel)

        if old is not None and read(rel) != old:
            raise SystemExit("File changed during install: " + rel)

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".stage107.tmp")

        try:
            tmp.write_text(content, encoding="utf-8", newline="\n")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

        written.append(rel)
        print("WRITTEN", rel)

except BaseException:
    for rel in reversed(written):
        old = backup / rel
        path = ROOT / rel

        if old.exists():
            shutil.copy2(old, path)
        else:
            path.unlink(missing_ok=True)

    raise

print(f"STAGE 10.7 FILES READY ({len(written)} written)")
'@

$temp = Join-Path `
([System.IO.Path]::GetTempPath()) `
("reviewlens-stage107-" + [guid]::NewGuid().ToString("N") + ".py")

try {
    [System.IO.File]::WriteAllText(
        $temp,
        $installer,
        [System.Text.UTF8Encoding]::new($false)
    )

    & $python $temp $Root $previewFlag

    if ($LASTEXITCODE -ne 0) {
        throw 'Installer stopped; check output.'
    }
}
finally {
    if (Test-Path -LiteralPath $temp) {
        Remove-Item -LiteralPath $temp -Force
    }
}

if ($Preview -or $SkipChecks) {
    return
}

Push-Location -LiteralPath $Root

try {
    & $python -m ruff check `
        src/reviewlens/marketplaces/live/dom_pool.py `
        src/reviewlens/marketplaces/live/transport.py `
        src/reviewlens/marketplaces/live/service.py `
        src/reviewlens/cli/live.py `
        tests/unit/test_dom_pool.py `
        --select I001, RUF100 --fix

    if ($LASTEXITCODE -ne 0) {
        throw 'Import check failed; files preserved.'
    }

    & $python -m ruff check src tests migrations

    if ($LASTEXITCODE -ne 0) {
        throw 'Ruff check failed; files preserved.'
    }

    & $python -m pytest tests/unit -q

    if ($LASTEXITCODE -ne 0) {
        throw 'Unit tests failed; files preserved.'
    }

    Write-Host 'STAGE 10.7 LOCAL CHECKS OK' -ForegroundColor Green
}
finally {
    Pop-Location
}