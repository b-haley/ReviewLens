from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Self

from reviewlens.collection.marketplaces.wb.identity import WbSourceError
from reviewlens.collection.marketplaces.wb.schemas import WbDataset, WbProduct, WbReview


@dataclass(frozen=True, slots=True)
class ReviewPage:
    items: tuple[WbReview, ...]
    next_cursor: str | None


class WbSource(Protocol):
    async def discover(self, query: str | None, nm_id: int | None) -> tuple[WbProduct, ...]: ...
    async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage: ...


class FixtureWbSource:
    """Local synthetic contract, NOT the response schema of a WB endpoint."""

    def __init__(self, dataset: WbDataset) -> None:
        self.dataset = dataset
        self.page_calls = 0

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(WbDataset.model_validate_json(path.read_bytes()))

    async def discover(self, query: str | None, nm_id: int | None) -> tuple[WbProduct, ...]:
        if (query is None) == (nm_id is None) or (query is not None and not query.strip()):
            raise WbSourceError("Specify a nonempty query or one product ID")
        if nm_id is not None:
            ids = {p.imt_id for p in self.dataset.products if p.nm_id == nm_id}
        else:
            needle = (query or "").strip().casefold()
            ids = {p.imt_id for p in self.dataset.products if needle in p.title.casefold()}
        return tuple(p for p in self.dataset.products if p.imt_id in ids)

    async def review_page(self, imt_id: int, cursor: str | None) -> ReviewPage:
        self.page_calls += 1
        pool = next((p for p in self.dataset.pools if p.imt_id == imt_id), None)
        if pool is None:
            raise WbSourceError("Unknown review pool")
        if cursor is None and not pool.pages:
            return ReviewPage((), None)
        if cursor is not None and not cursor.isdecimal():
            raise WbSourceError("Invalid fixture cursor")
        index = int(cursor) if cursor is not None else 0
        if index >= len(pool.pages):
            raise WbSourceError("Cursor outside fixture pages")
        next_cursor = str(index + 1) if index + 1 < len(pool.pages) else None
        return ReviewPage(pool.pages[index], next_cursor)
