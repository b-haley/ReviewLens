from dataclasses import dataclass

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity
from reviewlens.marketplaces.ozon.adapter import OzonSource
from reviewlens.marketplaces.ozon.identity import OzonSourceError, fixture_id
from reviewlens.marketplaces.ozon.schemas import OzonProduct, OzonReview


@dataclass(frozen=True, slots=True)
class OzonCollection:
    card: Card
    variants: tuple[Variant, ...]
    reviews: tuple[OzonReview, ...]
    exhausted: bool


async def collect_ozon(
    source: OzonSource, *, query: str | None, sku: int | None,
    card_limit: int, review_limit: int, max_pages: int,
) -> tuple[OzonCollection, ...]:
    if min(card_limit, review_limit, max_pages) < 1:
        raise ValueError("Collection limits must be positive")
    groups: dict[int, list[OzonProduct]] = {}
    for product in await source.discover(query, sku):
        groups.setdefault(product.linked_pool_id, []).append(product)
    result = []
    for linked_pool_id, products in list(groups.items())[:card_limit]:
        first = min(products, key=lambda p: p.sku)
        card = Card(
            CardIdentity(Marketplace.OZON, fixture_id("pool", linked_pool_id)), first.title,
            f"https://example.invalid/ozon/product/{first.sku}/", brand=first.brand,
        )
        variants = tuple(
            Variant(Marketplace.OZON, fixture_id("sku", p.sku), card.id, p.title,
                    external_product_id=str(p.sku), brand=p.brand,
                    model_name=p.model_name, color=p.color)
            for p in sorted(products, key=lambda p: p.sku)
        )
        reviews, exhausted = await collect_reviews(source, linked_pool_id, review_limit, max_pages)
        result.append(OzonCollection(card, variants, reviews, exhausted))
    return tuple(result)


async def collect_reviews(
    source: OzonSource, linked_pool_id: int, limit: int, max_pages: int,
) -> tuple[tuple[OzonReview, ...], bool]:
    if min(limit, max_pages) < 1:
        raise ValueError("Review limits must be positive")
    seen: dict[str, OzonReview] = {}
    cursors: set[str] = set()
    cursor = None
    for _ in range(max_pages):
        page = await source.review_page(linked_pool_id, cursor)
        for index, review in enumerate(page.items):
            previous = seen.get(review.id)
            if previous is not None:
                if previous != review:
                    raise OzonSourceError("Conflicting duplicate review")
                continue
            if seen and review.published_at > next(reversed(seen.values())).published_at:
                raise OzonSourceError("Source violated newest-first order")
            seen[review.id] = review
            if len(seen) == limit:
                exhausted = page.next_cursor is None and index == len(page.items) - 1
                return tuple(seen.values()), exhausted
        if page.next_cursor is None:
            return tuple(seen.values()), True
        if page.next_cursor in cursors:
            raise OzonSourceError("Repeated pagination cursor")
        cursors.add(page.next_cursor)
        cursor = page.next_cursor
    raise OzonSourceError("Page limit reached before required coverage")
