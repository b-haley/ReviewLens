from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import IdentityKind
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import CardIdentity, utc_now


@dataclass(frozen=True, slots=True)
class Card:
    identity: CardIdentity
    title: str
    canonical_url: str
    identity_kind: IdentityKind = IdentityKind.NATIVE
    id: UUID = field(default_factory=uuid4)
    brand: str | None = None
    category_external_id: str | None = None
    seller_external_id: str | None = None
    source_rating: float | None = None
    source_review_count: int | None = None
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.source_rating is not None and not 0 <= self.source_rating <= 5:
            raise DomainError("Card rating must be between 0 and 5")
        if self.source_review_count is not None and self.source_review_count < 0:
            raise DomainError("Review count cannot be negative")
