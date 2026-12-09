from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, text

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import CacheDecision, CachePolicy, Coverage
from reviewlens.collection.marketplaces.wb.fixture_collector import WbCollection
from reviewlens.collection.marketplaces.wb.normalization import normalize_review
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import utc_now
from reviewlens.storage.database import create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import reviews
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


async def smoke_wb_storage(root: Path, collections: tuple[WbCollection, ...]) -> None:
    """Exercise existing repositories on the isolated test DB; always roll back."""
    settings = load_settings(root)
    engine = create_database_engine(root, target="test")
    try:
        async with SqlUnitOfWork(session_factory(engine)) as uow:
            actual_db = (await uow.session.execute(text("SELECT current_database()"))).scalar_one()
            if actual_db != settings.database.test_name or not actual_db.endswith("_test"):
                raise RuntimeError("Refusing to write outside test database")
            for batch in collections:
                scope_key = batch.card.identity.external_card_id
                await lock_scope(uow.session, scope_key)
                card = await uow.cards.upsert(batch.card)
                variants = await uow.variants.upsert_many(tuple(
                    replace(v, card_id=card.id) for v in batch.variants
                ))
                items = tuple(normalize_review(
                    raw, card, variants, settings.app.normalization_version,
                ) for raw in batch.reviews)
                await uow.reviews.upsert_many(items)
                repeated = await uow.reviews.upsert_many(items)
                if repeated.unchanged != len(items):
                    raise RuntimeError("Review idempotency check failed")
                external_ids = tuple(r.identity.external_review_id for r, _ in items)
                stored = (await uow.session.execute(select(
                    reviews.c.external_review_id, reviews.c.id,
                ).where(reviews.c.marketplace == "wb", reviews.c.card_id == card.id,
                        reviews.c.external_review_id.in_(external_ids)))).all()
                ids = dict(stored)
                scope = await uow.collection.ensure_scope("wb", scope_key, card.id)
                key = build_coverage_key({
                    "source": "synthetic", "scope": scope_key, "sort": "newest",
                    "version": settings.wb.adapter_version,
                })
                state = await uow.collection.ensure_state(scope, key, "newest")
                now = utc_now()
                coverage = Coverage(now, len(items), batch.exhausted, True)
                dates = tuple(r.published_at for r in batch.reviews)
                checkpoint = Checkpoint(
                    state, "restart", None, max(dates, default=None),
                    min(dates, default=None), external_ids[:1] + external_ids[-1:]
                    if len(external_ids) > 1 else external_ids, now,
                )
                await uow.collection.save(
                    state, coverage, tuple(ids[k] for k in external_ids), checkpoint,
                )
                cached = await uow.collection.get(state)
                if cached != coverage or await uow.collection.checkpoint(state) != checkpoint:
                    raise RuntimeError("WB coverage persistence check failed")
                decision = CachePolicy.evaluate(
                    CacheMode.AUTO, cached, limit=max(1, len(items)),
                    ttl=timedelta(hours=settings.cache.reviews_ttl_hours), now=now,
                )
                if decision != CacheDecision.HIT:
                    raise RuntimeError("Expected fresh WB coverage")
            await uow.session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            # No commit: SqlUnitOfWork rolls back on exit, including synthetic data.
    finally:
        await engine.dispose()
