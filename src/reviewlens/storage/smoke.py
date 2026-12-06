from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import Coverage
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity, ReviewIdentity, utc_now
from reviewlens.storage.database import Target, create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import (
    cards,
    collection_checkpoints,
    review_revisions,
    reviews,
)
from reviewlens.storage.repositories.discovery import DiscoveryEntry
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


async def smoke_database(root: Path, target: Target = "main") -> None:
    latest = ScriptDirectory.from_config(Config(str(root / "alembic.ini"))).get_current_head()
    engine = create_database_engine(root, target=target)
    factory = session_factory(engine)
    key = f"smoke-{uuid4()}"
    identity = CardIdentity(Marketplace.WB, key)
    try:
        async with SqlUnitOfWork(factory) as uow:
            session = uow.session
            role = (await session.execute(text("""
                SELECT current_database() AS db, rolsuper AS superuser,
                    has_schema_privilege(current_user, 'public', 'CREATE') AS can_create
                FROM pg_roles WHERE rolname = current_user
            """))).mappings().one()
            require(not role.superuser and not role.can_create, "Application role has excessive privileges")
            if target == "test":
                require(role.db.endswith("_test"), "Refusing tests outside test database")
            version = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            require(version == latest, "Unexpected database migration revision")
            similarity = (await session.execute(text(
                "SELECT CAST(:a AS vector) <=> CAST(:b AS vector)"
            ), {"a": "[1,0,0]", "b": "[1,0,0]"})).scalar_one()
            require(abs(float(similarity)) < 1e-8, "Vector test failed")
            await lock_scope(session, key)
            card = await uow.cards.upsert(Card(identity, "Synthetic smoke Card", ""))
            duplicate = await uow.cards.upsert(Card(identity, card.title, card.canonical_url))
            require(card.id == duplicate.id, "Card upsert duplicated identity")
            require(await uow.cards.get(identity) == card, "Card read mismatch")
            variant = Variant(Marketplace.WB, key, card.id, "Synthetic Variant")
            saved, = await uow.variants.upsert_many((variant,))
            repeated, = await uow.variants.upsert_many((replace(variant, id=uuid4()),))
            require(saved.id == repeated.id, "Variant upsert duplicated identity")
            review = Review(ReviewIdentity(Marketplace.WB, key), card.id, variant_id=saved.id)
            revision = ReviewRevision(review.id, 1, card.id, "smoke-hash", "smoke",
                                      variant_id_at_collection=saved.id, rating=5)
            require((await uow.reviews.upsert_many(((review, revision),))).inserted == 1,
                    "Review insert failed")
            require((await uow.reviews.upsert_many(((review, revision),))).unchanged == 1,
                    "Review upsert duplicated identity or revision")
            changed = replace(revision, rating=4, content_hash="smoke-hash-2")
            require((await uow.reviews.upsert_many(((review, changed),))).updated == 1,
                    "Review update failed")
            review_id = (await session.execute(select(reviews.c.id).where(
                reviews.c.external_review_id == key, reviews.c.marketplace == Marketplace.WB,
            ))).scalar_one()
            count = (await session.execute(select(func.count()).select_from(review_revisions).where(
                review_revisions.c.review_id == review_id,
            ))).scalar_one()
            require(count == 2, "Review revision history mismatch")
            discovery = DiscoveryEntry(key, "wb", "query", "smoke", "relevance", "smoke",
                                       utc_now(), True, (card.id,))
            await uow.discovery.save(discovery)
            require(await uow.discovery.get(key) == discovery, "Discovery cache read failed")
            scope = await uow.collection.ensure_scope("wb", key, card.id)
            coverage_key = build_coverage_key({"scope": key, "sort": "newest", "version": "smoke"})
            state = await uow.collection.ensure_state(scope, coverage_key, "newest")
            now = utc_now()
            coverage = Coverage(now, 1, True, True)
            checkpoint = Checkpoint(state, "cursor", None, now, now, (key,), now)
            await uow.collection.save(state, coverage, (review_id,), checkpoint)
            require(await uow.collection.get(state) == coverage, "Coverage read failed")
            require(await uow.collection.checkpoint(state) == checkpoint, "Checkpoint read failed")
            # Exercise deferred foreign keys before rollback. No permanent records are committed.
            await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        async with factory() as session:
            card_count = (await session.execute(select(func.count()).select_from(cards).where(
                cards.c.external_card_id == key,
            ))).scalar_one()
            review_count = (await session.execute(select(func.count()).select_from(reviews).where(
                reviews.c.external_review_id == key,
            ))).scalar_one()
            checkpoint_count = (await session.execute(select(func.count()).select_from(
                collection_checkpoints,
            ).where(collection_checkpoints.c.state_id == state))).scalar_one()
            require(card_count == review_count == checkpoint_count == 0, "Rollback verification failed")
    finally:
        await engine.dispose()
