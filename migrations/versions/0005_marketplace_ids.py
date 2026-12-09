"""Allow registered marketplace identifiers without rewriting existing rows."""
from alembic import op

revision = "0005_marketplace_ids"
down_revision = "0004_review_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("cards", "discovery_cache"):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_marketplace_valid")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_marketplace_valid CHECK (marketplace ~ '^[a-z][a-z0-9_-]{{0,62}}$') NOT VALID")


def downgrade() -> None:
    # Reject downgrade if other sources have already been persisted.
    for table in ("cards", "discovery_cache"):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_marketplace_valid")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_marketplace_valid CHECK (marketplace = 'wb')")
