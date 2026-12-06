"""Store partial user corrections for ABSA review classifications."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_review_feedback"
down_revision = "0003_wb_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_feedback",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("product_sku", sa.BigInteger(), nullable=False),
        sa.Column("review_text", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("rejected_metric", sa.Text(), nullable=False),
        sa.Column("model_labels", JSONB(), nullable=False),
        sa.Column("uncertain_heads", JSONB(), nullable=False),
        sa.Column("user_labels", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("product_sku > 0", name="product_sku_positive"),
    )
    op.create_index("ix_review_feedback_product_sku", "review_feedback", ["product_sku"])


def downgrade() -> None:
    op.drop_table("review_feedback")
