"""Restrict new catalogue/cache writes to the supported marketplace."""

from alembic import op

revision = "0003_wb_only"
down_revision = "0002_collection_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NOT VALID preserves historical rows without allowing new unsupported rows.
    op.execute("ALTER TABLE cards DROP CONSTRAINT ck_cards_marketplace_valid")
    op.execute("ALTER TABLE cards ADD CONSTRAINT ck_cards_marketplace_valid CHECK (marketplace = 'wb') NOT VALID")
    op.execute("ALTER TABLE discovery_cache DROP CONSTRAINT ck_discovery_cache_marketplace_valid")
    op.execute("ALTER TABLE discovery_cache ADD CONSTRAINT ck_discovery_cache_marketplace_valid CHECK (marketplace = 'wb') NOT VALID")


def downgrade() -> None:
    # The former check is restored from the historical migration contract.
    op.execute("ALTER TABLE cards DROP CONSTRAINT ck_cards_marketplace_valid")
    op.execute("ALTER TABLE cards ADD CONSTRAINT ck_cards_marketplace_valid CHECK (marketplace IN ('wb', 'ozon')) NOT VALID")
    op.execute("ALTER TABLE discovery_cache DROP CONSTRAINT ck_discovery_cache_marketplace_valid")
    op.execute("ALTER TABLE discovery_cache ADD CONSTRAINT ck_discovery_cache_marketplace_valid CHECK (marketplace IN ('wb', 'ozon')) NOT VALID")
