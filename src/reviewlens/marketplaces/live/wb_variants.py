"""Use the published Wildberries review filters as variant selectors."""

import asyncio
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from reviewlens.marketplaces.live.contracts import ContractError
from reviewlens.marketplaces.live.observations import safe_image
from reviewlens.marketplaces.live.wb_fast import ITEM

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


async def variants_on_page(page) -> tuple[ReviewVariant, ...]:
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
            found.setdefault(sku, ReviewVariant(sku, (row["title"] or row["alt"] or str(sku))[:120], image))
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
