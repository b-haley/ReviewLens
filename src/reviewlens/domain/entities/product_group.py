from dataclasses import dataclass, field
from uuid import UUID, uuid4

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import GroupingStatus
from reviewlens.domain.exceptions import DomainError


@dataclass(frozen=True, slots=True)
class ProductGroup:
    card_id: UUID
    grouping_revision_id: UUID
    group_key: str
    variant_ids: tuple[UUID, ...]
    grouping_status: GroupingStatus
    grouping_confidence: float
    id: UUID = field(default_factory=uuid4)
    display_name: str = ""

    def __post_init__(self) -> None:
        if not self.group_key.strip() or not self.variant_ids:
            raise DomainError("ProductGroup requires a key and variants")
        if len(set(self.variant_ids)) != len(self.variant_ids):
            raise DomainError("Duplicate variants in ProductGroup")
        if not 0 <= self.grouping_confidence <= 1:
            raise DomainError("Invalid grouping confidence")

    def validate_membership(self, card: Card, variants: tuple[Variant, ...]) -> None:
        if card.id != self.card_id or set(self.variant_ids) != {v.id for v in variants}:
            raise DomainError("ProductGroup membership mismatch")
        if any(v.card_id != card.id or v.marketplace != card.identity.marketplace for v in variants):
            raise DomainError("Variants must belong to the same Card and marketplace")
