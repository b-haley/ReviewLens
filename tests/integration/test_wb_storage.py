import os
from pathlib import Path

import pytest

from reviewlens.collectors.wb import collect_wb
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.storage.wb_demo import smoke_wb_storage


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
@pytest.mark.asyncio
async def test_wb_storage() -> None:
    root = Path(__file__).resolve().parents[2]
    source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
    batches = await collect_wb(source, query="Demo headphones", nm_id=None,
                               card_limit=10, review_limit=10, max_pages=5)
    await smoke_wb_storage(root, batches)
