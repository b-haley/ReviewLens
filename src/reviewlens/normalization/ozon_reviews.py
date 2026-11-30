import hashlib
import json
import re
import unicodedata

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import ReviewIdentity
from reviewlens.marketplaces.ozon.identity import fixture_id
from reviewlens.marketplaces.ozon.schemas import OzonReview


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_review(
    raw: OzonReview, card: Card, variants: tuple[Variant, ...], version: str,
) -> tuple[Review, ReviewRevision]:
    if card.identity.marketplace != Marketplace.OZON or any(
        v.marketplace != Marketplace.OZON or v.card_id != card.id for v in variants
    ):
        raise ValueError("Invalid Ozon card or variant membership")
    by_product = {v.external_product_id: v.id for v in variants}
    variant_id = by_product.get(str(raw.sku)) if raw.sku is not None else None
    normalized = None if raw.text is None else " ".join(
        unicodedata.normalize("NFKC", raw.text).split(),
    )
    lexical = None if normalized is None else " ".join(
        re.findall(r"\w+", normalized.casefold()),
    )
    payload = raw.model_dump(mode="json")
    content_hash = digest(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    review = Review(
        ReviewIdentity(Marketplace.OZON, fixture_id("review", raw.id)),
        card.id, variant_id=variant_id,
    )
    revision = ReviewRevision(
        review.id, 1, card.id, content_hash, version,
        variant_id_at_collection=variant_id, rating=raw.rating,
        text_original=raw.text, text_normalized=normalized, text_lexical=lexical,
        text_hash=digest(normalized) if normalized else None,
        published_at=raw.published_at, photo_count=raw.photo_count,
        has_photo=None if raw.photo_count is None else raw.photo_count > 0,
    )
    return review, revision
