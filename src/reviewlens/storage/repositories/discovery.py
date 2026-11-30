from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.domain.value_objects import require_aware
from reviewlens.storage.models.schema import (
    cards,
    discovery_cache,
    discovery_cache_items,
)


@dataclass(frozen=True, slots=True)
class DiscoveryEntry:
    cache_key: str
    marketplace: str
    input_type: str
    input_value: str
    card_sort: str
    adapter_version: str
    fetched_at: datetime
    exhausted: bool
    card_ids: tuple[UUID, ...]


class SqlDiscoveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, cache_key: str) -> DiscoveryEntry | None:
        row = (await self.session.execute(select(discovery_cache).where(
            discovery_cache.c.cache_key == cache_key,
        ).with_for_update(read=True))).mappings().one_or_none()
        if row is None:
            return None
        ids = (await self.session.execute(select(discovery_cache_items.c.card_id).where(
            discovery_cache_items.c.cache_id == row.id,
        ).order_by(discovery_cache_items.c.position))).scalars().all()
        return DiscoveryEntry(row.cache_key, row.marketplace, row.input_type, row.input_value,
                              row.card_sort, row.adapter_version, row.fetched_at,
                              row.exhausted, tuple(ids))

    async def save(self, entry: DiscoveryEntry) -> None:
        require_aware(entry.fetched_at)
        if len(set(entry.card_ids)) != len(entry.card_ids):
            raise ValueError("Duplicate Card in discovery cache")
        if entry.card_ids:
            found = (await self.session.execute(select(cards.c.id).where(
                cards.c.id.in_(entry.card_ids), cards.c.marketplace == entry.marketplace,
            ))).scalars().all()
            if set(found) != set(entry.card_ids):
                raise ValueError("Discovery cache contains a Card from another marketplace")
        values = {"cache_key": entry.cache_key, "marketplace": entry.marketplace,
                  "input_type": entry.input_type, "input_value": entry.input_value,
                  "card_sort": entry.card_sort, "adapter_version": entry.adapter_version,
                  "fetched_at": entry.fetched_at, "exhausted": entry.exhausted}
        statement = insert(discovery_cache).values(id=uuid4(), **values)
        statement = statement.on_conflict_do_update(
            index_elements=[discovery_cache.c.cache_key],
            set_={"fetched_at": entry.fetched_at, "exhausted": entry.exhausted},
            where=(discovery_cache.c.fetched_at <= entry.fetched_at),
        ).returning(discovery_cache.c.id)
        cache_id = (await self.session.execute(statement)).scalar_one_or_none()
        if cache_id is None:
            return  # A newer successful collection is already stored.
        await self.session.execute(delete(discovery_cache_items).where(
            discovery_cache_items.c.cache_id == cache_id,
        ))
        if entry.card_ids:
            await self.session.execute(insert(discovery_cache_items), [
                {"cache_id": cache_id, "position": pos, "card_id": card_id}
                for pos, card_id in enumerate(entry.card_ids)
            ])
