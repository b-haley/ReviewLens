import os
from pathlib import Path

import pytest

from reviewlens.storage.smoke import smoke_database


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
@pytest.mark.asyncio
async def test_postgres_upserts_cache_and_rollback() -> None:
    await smoke_database(Path(__file__).resolve().parents[2], "test")
