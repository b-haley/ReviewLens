from dataclasses import asdict
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.application.ports.repositories import WriteResult
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.value_objects import utc_now
from reviewlens.storage.models.schema import review_revisions, reviews


class SqlReviewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_many(self, items: tuple[tuple[Review, ReviewRevision], ...]) -> WriteResult:
        inserted = updated = unchanged = 0
        for review, revision in sorted(items, key=lambda pair: (
            pair[0].identity.marketplace, pair[0].identity.external_review_id,
        )):
            if (revision.review_id != review.id or revision.card_id_at_collection != review.card_id
                    or revision.variant_id_at_collection != review.variant_id):
                raise ValueError("Review and revision identity mismatch")
            now = utc_now()
            values = asdict(review)
            del values["identity"]
            values.update(marketplace=review.identity.marketplace,
                          external_review_id=review.identity.external_review_id,
                          current_revision_id=None, last_seen_at=now)
            statement = insert(reviews).values(**values).on_conflict_do_nothing(
                index_elements=[reviews.c.marketplace, reviews.c.external_review_id]
            ).returning(reviews.c.id)
            new = (await self.session.execute(statement)).scalar_one_or_none()
            row = (await self.session.execute(select(reviews).where(
                reviews.c.marketplace == review.identity.marketplace,
                reviews.c.external_review_id == review.identity.external_review_id,
            ).with_for_update())).mappings().one()
            current = None
            if row.current_revision_id is not None:
                current = (await self.session.execute(select(review_revisions).where(
                    review_revisions.c.id == row.current_revision_id,
                ))).mappings().one()
            revision_values = asdict(revision)
            # Compare actual analytical fields as well as the supplied content hash.
            semantic = {key: value for key, value in revision_values.items()
                        if key not in {"id", "review_id", "revision_number", "collected_at"}}
            changed = current is None or any(current[key] != value for key, value in semantic.items())
            revision_id = row.current_revision_id
            if changed:
                revision_id = uuid4()
                await self.session.execute(insert(review_revisions).values(
                    **semantic, id=revision_id, review_id=row.id,
                    revision_number=1 if current is None else current.revision_number + 1,
                    collected_at=revision.collected_at,
                ))
            await self.session.execute(update(reviews).where(reviews.c.id == row.id).values(
                card_id=review.card_id, variant_id=review.variant_id, current_revision_id=revision_id,
                identity_quality=review.identity_quality, last_seen_at=now,
                source_deleted=review.source_deleted,
            ))
            if new is not None:
                inserted += 1
            elif changed or row.source_deleted != review.source_deleted:
                updated += 1
            else:
                unchanged += 1
        return WriteResult(inserted, updated, unchanged)
