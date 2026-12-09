"""Store user corrections independently of provisional DOM review IDs."""

import asyncio
import sys
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from reviewlens.analysis.review_feedback import ReviewFeedback
from reviewlens.storage.database import Target, create_database_engine
from reviewlens.storage.models.schema import review_feedback


def save_review_feedback_blocking(root: Path, feedback: ReviewFeedback) -> None:
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(save_review_feedback(root, feedback), loop_factory=loop_factory)


async def save_review_feedback(root: Path, feedback: ReviewFeedback, *, target: Target = "main") -> None:
    engine = create_database_engine(root, target=target)
    try:
        # A retry after a lost commit response must keep the original submission unique.
        statement = insert(review_feedback).values(
            id=feedback.id, revision_id=feedback.revision_id, product_sku=feedback.product_sku,
            review_text=feedback.text_for_storage, model_version=feedback.model_version,
            rejected_metric=feedback.rejected_metric, model_labels=feedback.prediction.labels,
            uncertain_heads=sorted(feedback.prediction.uncertain), user_labels=feedback.labels,
        ).on_conflict_do_nothing(index_elements=[review_feedback.c.id])
        async with engine.begin() as connection:
            await connection.execute(statement)
    finally:
        await engine.dispose()
