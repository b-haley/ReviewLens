from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from reviewlens.domain.value_objects import require_aware


@dataclass(frozen=True, slots=True)
class Checkpoint:
    state_id: UUID
    pagination_kind: str
    cursor: str | None
    newest_at: datetime | None
    oldest_at: datetime | None
    boundary_ids: tuple[str, ...]
    updated_at: datetime

    def __post_init__(self) -> None:
        for value in (self.newest_at, self.oldest_at, self.updated_at):
            require_aware(value)
        if self.newest_at and self.oldest_at and self.oldest_at > self.newest_at:
            raise ValueError("Invalid checkpoint interval")
