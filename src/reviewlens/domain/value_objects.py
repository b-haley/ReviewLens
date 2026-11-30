from dataclasses import dataclass
from datetime import UTC, datetime

from reviewlens.domain.enums import Marketplace
from reviewlens.domain.exceptions import DomainError


def utc_now() -> datetime:
    return datetime.now(UTC)


def require_aware(value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise DomainError("Timestamp must be timezone-aware")


@dataclass(frozen=True, slots=True)
class CardIdentity:
    marketplace: Marketplace
    external_card_id: str

    def __post_init__(self) -> None:
        if not self.external_card_id.strip():
            raise DomainError("Card identity cannot be empty")


@dataclass(frozen=True, slots=True)
class ReviewIdentity:
    marketplace: Marketplace
    external_review_id: str

    def __post_init__(self) -> None:
        if not self.external_review_id.strip():
            raise DomainError("Review identity cannot be empty")


@dataclass(frozen=True, slots=True)
class JobLimits:
    max_cards: int
    max_reviews: int
