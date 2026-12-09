from dataclasses import dataclass

from reviewlens.collection.marketplaces.wb.adapter import WbSource
from reviewlens.collection.marketplaces.wb.identity import WbSourceError, fixture_id
from reviewlens.collection.marketplaces.wb.schemas import WbProduct, WbReview
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity


@dataclass(frozen=True, slots=True)
class WbCollection:
    card: Card
    variants: tuple[Variant, ...]
    reviews: tuple[WbReview, ...]
    exhausted: bool


async def collect_wb(
    source: WbSource, *, query: str | None, nm_id: int | None,
    card_limit: int, review_limit: int, max_pages: int,
) -> tuple[WbCollection, ...]:
    if min(card_limit, review_limit, max_pages) < 1:
        raise ValueError("Collection limits must be positive")
    groups: dict[int, list[WbProduct]] = {}
    for product in await source.discover(query, nm_id):
        groups.setdefault(product.imt_id, []).append(product)
    result = []
    for imt_id, products in list(groups.items())[:card_limit]:
        first = min(products, key=lambda p: p.nm_id)
        card = Card(
            CardIdentity(Marketplace.WB, fixture_id("imt", imt_id)), first.title,
            f"https://example.invalid/wb/catalog/{first.nm_id}/detail.aspx", brand=first.brand,
        )
        variants = tuple(
            Variant(Marketplace.WB, fixture_id("nm", p.nm_id), card.id, p.title,
                    external_product_id=str(p.nm_id), brand=p.brand,
                    model_name=p.model_name, color=p.color)
            for p in sorted(products, key=lambda p: p.nm_id)
        )
        reviews, exhausted = await collect_reviews(source, imt_id, review_limit, max_pages)
        result.append(WbCollection(card, variants, reviews, exhausted))
    return tuple(result)


async def collect_reviews(
    source: WbSource, imt_id: int, limit: int, max_pages: int,
) -> tuple[tuple[WbReview, ...], bool]:
    if min(limit, max_pages) < 1:
        raise ValueError("Review limits must be positive")
    seen: dict[str, WbReview] = {}
    cursors: set[str] = set()
    cursor = None
    for _ in range(max_pages):
        page = await source.review_page(imt_id, cursor)
        for index, review in enumerate(page.items):
            previous = seen.get(review.id)
            if previous is not None:
                if previous != review:
                    raise WbSourceError("Conflicting duplicate review")
                continue
            if seen and review.published_at > next(reversed(seen.values())).published_at:
                raise WbSourceError("Source violated newest-first order")
            seen[review.id] = review
            if len(seen) == limit:
                exhausted = page.next_cursor is None and index == len(page.items) - 1
                return tuple(seen.values()), exhausted
        if page.next_cursor is None:
            return tuple(seen.values()), True
        if page.next_cursor in cursors:
            raise WbSourceError("Repeated pagination cursor")
        cursors.add(page.next_cursor)
        cursor = page.next_cursor
    raise WbSourceError("Page limit reached before required coverage")
