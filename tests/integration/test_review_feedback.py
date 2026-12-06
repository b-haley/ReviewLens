import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from reviewlens.analysis.absa import Prediction
from reviewlens.analysis.review_feedback import ReviewFeedback
from reviewlens.config.loader import load_settings
from reviewlens.storage.database import create_database_engine
from reviewlens.storage.models.schema import review_feedback
from reviewlens.storage.review_feedback import save_review_feedback


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
def test_user_feedback_persists_partial_labels_once():
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(_verify_feedback(), loop_factory=loop_factory)


async def _verify_feedback():
    root = Path(__file__).resolve().parents[2]
    correction = ReviewFeedback(
        uuid4(), uuid4(), 42, "Коробка повреждена", "wb-absa-v4", "delivery_issue_ratio",
        Prediction({"delivery": "negative", "packaging": "not_mentioned"}, frozenset({"size"}), False),
        {"packaging": "negative"},
    )
    engine = create_database_engine(root, target="test")
    verified = False
    try:
        async with engine.connect() as connection:
            actual = (await connection.execute(text("SELECT current_database()"))).scalar_one()
        assert actual == load_settings(root).database.test_name and actual.endswith("_test")
        verified = True
        await save_review_feedback(root, correction, target="test")
        await save_review_feedback(root, correction, target="test")
        async with engine.connect() as connection:
            row = (await connection.execute(select(review_feedback).where(review_feedback.c.id == correction.id))).one()
        assert row.review_text == correction.text
        assert row.user_labels == {"packaging": "negative"}
        assert row.model_labels["delivery"] == "negative"
        assert row.uncertain_heads == ["size"]
    finally:
        try:
            if verified:
                async with engine.begin() as connection:
                    await connection.execute(delete(review_feedback).where(review_feedback.c.id == correction.id))
        finally:
            await engine.dispose()
