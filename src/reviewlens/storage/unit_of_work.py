from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reviewlens.storage.repositories.cache import SqlCollectionRepository
from reviewlens.storage.repositories.catalog import (
    SqlCardRepository,
    SqlVariantRepository,
)
from reviewlens.storage.repositories.discovery import SqlDiscoveryRepository
from reviewlens.storage.repositories.reviews import SqlReviewRepository


class SqlUnitOfWork:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.session: AsyncSession
        self.cards: SqlCardRepository
        self.variants: SqlVariantRepository
        self.reviews: SqlReviewRepository
        self.collection: SqlCollectionRepository
        self.discovery: SqlDiscoveryRepository

    async def __aenter__(self) -> Self:
        self.session = self.factory()
        self.cards = SqlCardRepository(self.session)
        self.variants = SqlVariantRepository(self.session)
        self.reviews = SqlReviewRepository(self.session)
        self.collection = SqlCollectionRepository(self.session)
        self.discovery = SqlDiscoveryRepository(self.session)
        return self

    async def commit(self) -> None:
        await self.session.commit()

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            await self.session.rollback()
        finally:
            await self.session.close()
