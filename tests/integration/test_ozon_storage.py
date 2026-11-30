import asyncio
import os
from pathlib import Path

import pytest

from reviewlens.collectors.ozon import collect_ozon
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource
from reviewlens.storage.ozon_demo import smoke_ozon_storage


async def _check_storage() -> None:
    root = Path(__file__).resolve().parents[2]
    source = FixtureOzonSource.from_file(root / "tests/fixtures/ozon/synthetic.json")
    batches = await collect_ozon(source, query="Demo speakers", sku=None,
                                 card_limit=10, review_limit=10, max_pages=5)
    await smoke_ozon_storage(root, batches)


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
def test_ozon_storage() -> None:
    asyncio.run(_check_storage(), loop_factory=asyncio.SelectorEventLoop)
