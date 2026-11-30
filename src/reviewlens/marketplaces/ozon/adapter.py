from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Self

from reviewlens.marketplaces.ozon.identity import OzonSourceError
from reviewlens.marketplaces.ozon.schemas import OzonDataset, OzonProduct, OzonReview


@dataclass(frozen=True, slots=True)
class ReviewPage:
    items: tuple[OzonReview, ...]
    next_cursor: str | None


class OzonSource(Protocol):
    async def discover(self, query: str | None, sku: int | None) -> tuple[OzonProduct, ...]: ...
    async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage: ...


class FixtureOzonSource:
    """Local synthetic contract, NOT a response schema of any Ozon endpoint."""

    def __init__(self, dataset: OzonDataset) -> None:
        self.dataset = dataset
        self.page_calls = 0

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(OzonDataset.model_validate_json(path.read_bytes()))

    async def discover(self, query: str | None, sku: int | None) -> tuple[OzonProduct, ...]:
        if (query is None) == (sku is None) or (query is not None and not query.strip()):
            raise OzonSourceError("Specify a nonempty query or one product ID")
        if sku is not None:
            ids = {p.linked_pool_id for p in self.dataset.products if p.sku == sku}
        else:
            needle = (query or "").strip().casefold()
            ids = {p.linked_pool_id for p in self.dataset.products if needle in p.title.casefold()}
        return tuple(p for p in self.dataset.products if p.linked_pool_id in ids)

    async def review_page(self, linked_pool_id: int, cursor: str | None) -> ReviewPage:
        self.page_calls += 1
        pool = next((p for p in self.dataset.pools if p.linked_pool_id == linked_pool_id), None)
        if pool is None:
            raise OzonSourceError("Unknown review pool")
        if cursor is None and not pool.pages:
            return ReviewPage((), None)
        if cursor is not None and not cursor.isdecimal():
            raise OzonSourceError("Invalid fixture cursor")
        index = int(cursor) if cursor is not None else 0
        if index >= len(pool.pages):
            raise OzonSourceError("Cursor outside fixture pages")
        next_cursor = str(index + 1) if index + 1 < len(pool.pages) else None
        return ReviewPage(pool.pages[index], next_cursor)
