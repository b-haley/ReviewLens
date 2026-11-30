from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import IdentityQuality
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import ReviewIdentity, require_aware, utc_now


@dataclass(frozen=True, slots=True)
class Review:
    identity: ReviewIdentity
    card_id: UUID
    id: UUID = field(default_factory=uuid4)
    variant_id: UUID | None = None
    current_revision_id: UUID | None = None
    identity_quality: IdentityQuality = IdentityQuality.NATIVE
    first_seen_at: datetime = field(default_factory=utc_now)
    source_deleted: bool = False


@dataclass(frozen=True, slots=True)
class ReviewRevision:
    review_id: UUID
    revision_number: int
    card_id_at_collection: UUID
    content_hash: str
    normalization_version: str
    id: UUID = field(default_factory=uuid4)
    variant_id_at_collection: UUID | None = None
    rating: int | None = None
    text_original: str | None = None
    text_normalized: str | None = None
    text_lexical: str | None = None
    text_hash: str | None = None
    author_key: str | None = None
    published_at: datetime | None = None
    source_updated_at: datetime | None = None
    has_photo: bool | None = None
    photo_count: int | None = None
    has_video: bool | None = None
    video_count: int | None = None
    verified_purchase: bool | None = None
    collected_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.revision_number < 1 or not self.content_hash or not self.normalization_version:
            raise DomainError("Invalid Review revision")
        if self.rating is not None and not 1 <= self.rating <= 5:
            raise DomainError("Review rating must be between 1 and 5")
        if any(n is not None and n < 0 for n in (self.photo_count, self.video_count)):
            raise DomainError("Media count cannot be negative")
        for value in (self.published_at, self.source_updated_at, self.collected_at):
            require_aware(value)
