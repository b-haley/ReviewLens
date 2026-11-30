from dataclasses import asdict, replace
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity, utc_now
from reviewlens.storage.models.schema import (
    card_metadata_revisions,
    cards,
    variant_membership_history,
    variants,
)


class SqlCardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, identity: CardIdentity) -> Card | None:
        row = (await self.session.execute(select(cards).where(
            cards.c.marketplace == identity.marketplace,
            cards.c.external_card_id == identity.external_card_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Card(identity, row.title, row.canonical_url, IdentityKind(row.identity_kind),
                    row.id, row.brand, row.category_external_id, row.seller_external_id,
                    row.source_rating, row.source_review_count, row.created_at)

    async def upsert(self, card: Card) -> Card:
        values = asdict(card)
        del values["identity"]
        values.update(marketplace=card.identity.marketplace,
                      external_card_id=card.identity.external_card_id,
                      metadata_version=1, active=True, updated_at=utc_now(),
                      last_metadata_fetch_at=utc_now())
        statement = insert(cards).values(**values).on_conflict_do_nothing(
            index_elements=[cards.c.marketplace, cards.c.external_card_id]
        ).returning(cards.c.id)
        new = (await self.session.execute(statement)).scalar_one_or_none()
        row = (await self.session.execute(select(cards).where(
            cards.c.marketplace == card.identity.marketplace,
            cards.c.external_card_id == card.identity.external_card_id,
        ).with_for_update())).mappings().one()
        fields = ("title", "canonical_url", "identity_kind", "brand", "category_external_id",
                  "seller_external_id", "source_rating", "source_review_count", "active")
        payload = {key: values[key] for key in fields}
        changed = new is not None or any(row[key] != value for key, value in payload.items())
        version = row.metadata_version + int(changed and new is None)
        await self.session.execute(update(cards).where(cards.c.id == row.id).values(
            **payload, metadata_version=version, updated_at=values["updated_at"],
            last_metadata_fetch_at=values["last_metadata_fetch_at"],
        ))
        if changed:
            await self.session.execute(insert(card_metadata_revisions).values(
                id=uuid4(), card_id=row.id, metadata_version=version,
                metadata_payload=payload, created_at=utc_now(),
            ))
        return replace(card, id=row.id, created_at=row.created_at)


class SqlVariantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_many(self, variants_to_write: tuple[Variant, ...]) -> tuple[Variant, ...]:
        result = []
        for variant in sorted(variants_to_write, key=lambda v: (v.marketplace, v.external_variant_id)):
            now = utc_now()
            values = asdict(variant)
            values.update(attributes={}, identity_granularity="source", active=True,
                          created_at=now, updated_at=now)
            statement = insert(variants).values(**values).on_conflict_do_nothing(
                index_elements=[variants.c.marketplace, variants.c.external_variant_id]
            ).returning(variants.c.id)
            new = (await self.session.execute(statement)).scalar_one_or_none()
            row = (await self.session.execute(select(variants).where(
                variants.c.marketplace == Marketplace(variant.marketplace),
                variants.c.external_variant_id == variant.external_variant_id,
            ).with_for_update())).mappings().one()
            # Changing Card is a grouping-stage operation; avoid breaking current Review links.
            if row.card_id != variant.card_id:
                raise ValueError("Variant membership changed; explicit regrouping required")
            mutable = {key: value for key, value in values.items()
                       if key not in {"id", "marketplace", "external_variant_id", "created_at",
                                      "attributes", "identity_granularity"}}
            await self.session.execute(update(variants).where(variants.c.id == row.id).values(**mutable))
            if new is not None:
                await self.session.execute(insert(variant_membership_history).values(
                    id=uuid4(), variant_id=row.id, card_id=variant.card_id, valid_from=now,
                ))
            result.append(replace(variant, id=row.id))
        return tuple(result)
