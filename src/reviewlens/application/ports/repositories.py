from dataclasses import dataclass
from typing import Protocol

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.value_objects import CardIdentity


@dataclass(frozen=True, slots=True)
class WriteResult:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0


class CardRepository(Protocol):
    async def get(self, identity: CardIdentity) -> Card | None: ...
    async def upsert(self, card: Card) -> Card: ...


class VariantRepository(Protocol):
    async def upsert_many(self, variants: tuple[Variant, ...]) -> tuple[Variant, ...]: ...


class ReviewRepository(Protocol):
    async def upsert_many(self, reviews: tuple[tuple[Review, ReviewRevision], ...]) -> WriteResult: ...
