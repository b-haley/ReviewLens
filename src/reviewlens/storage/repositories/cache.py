from dataclasses import asdict
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.policy import Coverage
from reviewlens.storage.models.schema import (
    collection_checkpoints,
    collection_items,
    collection_states,
    review_scope_members,
    review_scopes,
    reviews,
)


class SqlCollectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_scope(self, marketplace: str, external_scope_id: str, card_id: UUID) -> UUID:
        statement = insert(review_scopes).values(id=uuid4(), marketplace=marketplace,
                                                external_scope_id=external_scope_id, card_id=card_id)
        statement = statement.on_conflict_do_nothing(
            index_elements=[review_scopes.c.marketplace, review_scopes.c.external_scope_id],
        )
        await self.session.execute(statement)
        row = (await self.session.execute(select(review_scopes).where(
            review_scopes.c.marketplace == marketplace,
            review_scopes.c.external_scope_id == external_scope_id,
        ))).mappings().one()
        if row.card_id != card_id:
            raise ValueError("Review scope belongs to another Card")
        return row.id

    async def ensure_state(self, scope_id: UUID, coverage_key: str, review_sort: str) -> UUID:
        statement = insert(collection_states).values(
            id=uuid4(), scope_id=scope_id, coverage_key=coverage_key, review_sort=review_sort,
            covered_count=0, exhausted=False, complete=False,
        ).on_conflict_do_nothing(index_elements=[collection_states.c.scope_id,
                                                collection_states.c.coverage_key])
        await self.session.execute(statement)
        row = (await self.session.execute(select(collection_states).where(
            collection_states.c.scope_id == scope_id,
            collection_states.c.coverage_key == coverage_key,
        ))).mappings().one()
        if row.review_sort != review_sort:
            raise ValueError("Coverage key must include sorting")
        return row.id

    async def get(self, state_id: UUID) -> Coverage | None:
        row = (await self.session.execute(select(collection_states).where(
            collection_states.c.id == state_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Coverage(row.last_success_at, row.covered_count, row.exhausted, row.complete)

    async def save(self, state_id: UUID, coverage: Coverage, ordered_ids: tuple[UUID, ...],
                   checkpoint: Checkpoint) -> None:
        from sqlalchemy import update

        if checkpoint.state_id != state_id or coverage.covered_count != len(ordered_ids):
            raise ValueError("Checkpoint and coverage mismatch")
        if len(set(ordered_ids)) != len(ordered_ids):
            raise ValueError("Duplicate Review in coverage")
        state = (await self.session.execute(select(collection_states).where(
            collection_states.c.id == state_id,
        ).with_for_update())).mappings().one()
        scope = (await self.session.execute(select(review_scopes).where(
            review_scopes.c.id == state.scope_id,
        ))).mappings().one()
        if ordered_ids:
            found = (await self.session.execute(select(reviews.c.id).where(
                reviews.c.id.in_(ordered_ids), reviews.c.card_id == scope.card_id,
                reviews.c.marketplace == scope.marketplace,
            ))).scalars().all()
            if set(found) != set(ordered_ids):
                raise ValueError("Coverage contains a Review from another Card or source")
        # Replace coverage positions only; Review and revision history remain untouched.
        await self.session.execute(delete(collection_items).where(collection_items.c.state_id == state_id))
        if ordered_ids:
            await self.session.execute(insert(collection_items), [
                {"state_id": state_id, "position": i, "review_id": key}
                for i, key in enumerate(ordered_ids)
            ])
            await self.session.execute(insert(review_scope_members).on_conflict_do_nothing(), [
                {"scope_id": scope.id, "review_id": key, "marketplace": scope.marketplace}
                for key in ordered_ids
            ])
        await self.session.execute(update(collection_states).where(
            collection_states.c.id == state_id,
        ).values(**asdict(coverage)))
        values = asdict(checkpoint)
        values["boundary_ids"] = list(checkpoint.boundary_ids)
        statement = insert(collection_checkpoints).values(**values)
        await self.session.execute(statement.on_conflict_do_update(
            index_elements=[collection_checkpoints.c.state_id],
            set_={key: value for key, value in values.items() if key != "state_id"},
        ))

    async def checkpoint(self, state_id: UUID) -> Checkpoint | None:
        row = (await self.session.execute(select(collection_checkpoints).where(
            collection_checkpoints.c.state_id == state_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Checkpoint(row.state_id, row.pagination_kind, row.cursor, row.newest_at,
                          row.oldest_at, tuple(row.boundary_ids), row.updated_at)
