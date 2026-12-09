"""Normalize confirmed SKU observations before persistence or analysis."""
from dataclasses import replace

from reviewlens.collection.marketplaces.wb.contracts import Batch, Product, product_path
from reviewlens.collection.marketplaces.wb.normalization import (
    normalize_review as normalize_wb,
)
from reviewlens.collection.marketplaces.wb.schemas import WbReview
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import IdentityKind
from reviewlens.domain.value_objects import CardIdentity, ReviewIdentity


def entities(product: Product):
    # Scope is deliberately a single SKU until shared-pool membership is independently verified.
    market = product.marketplace
    host = "https://www.wildberries.ru"
    card = Card(CardIdentity(market, f"live:sku:{product.sku}"), product.title,
                host + product_path(market, product.sku), identity_kind=IdentityKind.PROVISIONAL,
                brand=product.brand)
    variant = Variant(market, f"live:sku:{product.sku}", card.id, product.title,
                      external_product_id=str(product.sku), brand=product.brand)
    return card, (variant,)


def normalized(batch: Batch, card, variants, version: str):
    items = []
    for raw in batch.reviews:
        if raw.sku != batch.product.sku:
            raise ValueError("Unverified review SKU")
        payload = raw.model_dump(exclude={"sku"})
        review, revision = normalize_wb(WbReview(nm_id=raw.sku, **payload), card, variants, version)
        review = replace(review, identity=ReviewIdentity(batch.product.marketplace, raw.id))
        items.append((review, revision))
    return tuple(items)
