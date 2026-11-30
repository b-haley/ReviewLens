from dataclasses import dataclass, field
from uuid import UUID, uuid4

from reviewlens.domain.enums import Marketplace
from reviewlens.domain.exceptions import DomainError


@dataclass(frozen=True, slots=True)
class Variant:
    marketplace: Marketplace
    external_variant_id: str
    card_id: UUID
    title: str
    id: UUID = field(default_factory=uuid4)
    external_product_id: str | None = None
    brand: str | None = None
    model_name: str | None = None
    manufacturer_code: str | None = None
    color: str | None = None
    size: str | None = None

    def __post_init__(self) -> None:
        if not self.external_variant_id.strip():
            raise DomainError("Variant identity cannot be empty")
