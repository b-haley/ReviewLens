from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import ReviewSort
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now


@dataclass(frozen=True, slots=True)
class Snapshot:
    card_id: UUID
    grouping_revision_id: UUID
    review_revision_ids: tuple[UUID, ...]
    review_sort: ReviewSort
    snapshot_hash: str
    id: UUID = field(default_factory=uuid4)
    product_group_id: UUID | None = None
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if len(set(self.review_revision_ids)) != len(self.review_revision_ids):
            raise DomainError("Duplicate Review revision in Snapshot")
        if not self.snapshot_hash:
            raise DomainError("Snapshot hash cannot be empty")

    @property
    def review_count(self) -> int:
        return len(self.review_revision_ids)
