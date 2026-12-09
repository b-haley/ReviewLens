"""Use the published Wildberries review filters as variant selectors."""

import asyncio
import re
import time
from contextlib import suppress
from dataclasses import dataclass
from urllib.parse import urlsplit

from reviewlens.collection.marketplaces.wb.contracts import ContractError
from reviewlens.collection.marketplaces.wb.observations import (
    product_metadata,
    safe_image,
)
from reviewlens.collection.marketplaces.wb.wb_fast import ITEM

SWATCH = '[class*="feedbacksColorsItem--"]'
ALL = SWATCH + '[class*="isAll--"]'
VARIANT = SWATCH + ':not([class*="isAll--"])'
ACTIVE = '[class*="isActive--"]'
_IMAGE_SKU = re.compile(r"/([1-9][0-9]*)/images/")


@dataclass(frozen=True, slots=True)
class ReviewVariant:
    sku: int
    title: str
    image: str


async def single_variant_product_image(page, sku, variants):
    if len(variants) != 1:
        return None
    metadata_nodes = page.locator(
        'script[type="application/ld+json"], [data-testid="product-line-name"], [class*="productLineImg--"]',
    )
    html = await metadata_nodes.evaluate_all(
        "nodes => nodes.slice(0, 32).map(node => node.outerHTML).filter(html => html.length <= 65536).join('')",
    )
    metadata = await asyncio.to_thread(product_metadata, html, sku)
    if metadata.get("image_url"):
        return metadata["image_url"]
    variant = variants[0]
    return safe_image(variant.image) if variant.sku == sku else None


async def variants_on_page(page, *, wait_seconds=0) -> tuple[ReviewVariant, ...]:
    if wait_seconds:
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        # Reviews can be visible before the variant filters receive their image URLs.
        image = page.locator(VARIANT).locator('img[data-src-pb*="/images/"], img[src*="/images/"]').first
        with suppress(PlaywrightTimeout):
            await image.wait_for(state="attached", timeout=wait_seconds * 1000)
    swatches = await page.locator(VARIANT).evaluate_all("""nodes =>
        nodes.map(node => {
            const img = node.querySelector('img');
            return {title: (node.innerText || node.getAttribute('aria-label') || node.title || '').trim(),
                    image: img?.getAttribute('data-src-pb') || img?.getAttribute('src'),
                    alt: img?.alt};
        })""")
    found = {}
    for row in swatches[:150]:
        image = safe_image(row["image"])
        if not image:
            continue
        match = _IMAGE_SKU.search(urlsplit(image).path)
        if match:
            sku = int(match.group(1))
            description = next((value.strip() for value in (row["title"], row["alt"])
                                if value and value.strip().casefold() not in ("", "product image")), "Нет описания")
            found.setdefault(sku, ReviewVariant(sku, description[:120], image))
    return tuple(found.values())


def selector(sku: int | None):
    if sku is None:
        return ALL
    image = f'/{sku}/images/'
    return VARIANT + f':has(img[data-src-pb*="{image}"], img[src*="{image}"])'


async def _review_signature(page):
    return await page.locator(ITEM).evaluate_all("""nodes => nodes.slice(0, 3).map(node =>
        node.getAttribute('data-feedback-id') || node.getAttribute('data-review-id') || node.innerText)""")


async def choose_variant(page, sku, *, guard, timeout):
    target = selector(sku)
    if await page.locator(target).count() != 1:
        if sku is None and not await page.locator(SWATCH).count():
            return
        raise ContractError("Не удалось однозначно определить фильтр варианта на Wildberries.")
    if await page.locator(target + ACTIVE).count() == 1:
        return
    before = await _review_signature(page)
    guard()
    await page.locator(target).click(timeout=min(timeout, 5) * 1000)
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        guard()
        current = await _review_signature(page)
        if current and current != before and await page.locator(target + ACTIVE).count() == 1:
            if previous == current:
                guard()
                return
            previous = current
        else:
            previous = None
        await asyncio.sleep(.25)
    raise ContractError("Wildberries не подтвердил обновление отзывов для выбранного варианта.")
