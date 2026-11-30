"""Persist only verified per-SKU reviews using existing schema and repositories."""
import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

from sqlalchemy import select

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import Coverage
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity, ReviewIdentity
from reviewlens.marketplaces.live.contracts import Batch, Product, product_path
from reviewlens.marketplaces.ozon.schemas import OzonReview
from reviewlens.marketplaces.wb.schemas import WbReview
from reviewlens.normalization.ozon_reviews import normalize_review as normalize_ozon
from reviewlens.normalization.wb_reviews import normalize_review as normalize_wb
from reviewlens.storage.database import create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import reviews
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


def entities(product: Product):
    # Scope is deliberately a single SKU until shared-pool membership is independently verified.
    market = product.marketplace
    host = "https://www.wildberries.ru" if market == Marketplace.WB else "https://www.ozon.ru"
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
        if batch.product.marketplace == Marketplace.WB:
            review, revision = normalize_wb(WbReview(nm_id=raw.sku, **payload), card, variants, version)
        else:
            review, revision = normalize_ozon(OzonReview(sku=raw.sku, **payload), card, variants, version)
        review = replace(review, identity=ReviewIdentity(batch.product.marketplace, raw.id))
        items.append((review, revision))
    return tuple(items)


async def persist(root: Path, batch: Batch, version: str):
    engine = create_database_engine(root, target="main")
    try:
        async with SqlUnitOfWork(session_factory(engine)) as uow:
            card, variants = entities(batch.product)
            await lock_scope(uow.session, f"{batch.product.marketplace}:{card.identity.external_card_id}")
            card = await uow.cards.upsert(card)
            variants = await uow.variants.upsert_many(tuple(replace(v, card_id=card.id) for v in variants))
            items = normalized(batch, card, variants, version)
            external_ids = tuple(r.identity.external_review_id for r, _ in items)
            existing = (await uow.session.execute(select(reviews.c.external_review_id, reviews.c.card_id).where(
                reviews.c.marketplace == batch.product.marketplace, reviews.c.external_review_id.in_(external_ids),
            ))).all()
            if any(row.card_id != card.id for row in existing):
                raise ValueError("Review belongs to another SKU; explicit regrouping required")
            await uow.reviews.upsert_many(items)
            stored = (await uow.session.execute(select(reviews.c.external_review_id, reviews.c.id).where(
                reviews.c.marketplace == batch.product.marketplace, reviews.c.card_id == card.id,
                reviews.c.external_review_id.in_(external_ids),
            ))).all()
            by_id = dict(stored)
            scope = await uow.collection.ensure_scope(batch.product.marketplace, card.identity.external_card_id, card.id)
            key = build_coverage_key({"source": "live-v1", "sku": batch.product.sku, "sort": "sample"})
            state = await uow.collection.ensure_state(scope, key, "sample")
            dates = [r.published_at for r in batch.reviews]
            checkpoint = Checkpoint(state, "restart", None, max(dates, default=None), min(dates, default=None),
                                    tuple(external_ids[:1] + external_ids[-1:] if len(external_ids) > 1 else external_ids),
                                    batch.collected_at)
            coverage = Coverage(batch.collected_at, len(items), batch.exhausted,
                                batch.exhausted or batch.stop_reason == "requested_limit")
            await uow.collection.save(state, coverage, tuple(by_id[k] for k in external_ids), checkpoint)
            await uow.commit()
    finally:
        await engine.dispose()


async def save_batch(root: Path, batch: Batch, version: str):
    # Psycopg needs SelectorEventLoop on Windows; Playwright needs subprocess support.
    def worker():
        if sys.platform == "win32":
            asyncio.run(persist(root, batch, version), loop_factory=asyncio.SelectorEventLoop)
        else:
            asyncio.run(persist(root, batch, version))
    await asyncio.to_thread(worker)


def cache_path(root: Path, kind: str, key: object) -> Path:
    digest = hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return root / "var" / "cache" / "live-v1" / kind / (digest + ".json")


def write_cache(path: Path, data: str):
    from tempfile import NamedTemporaryFile
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
