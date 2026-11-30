import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0002_collection_cache'
down_revision = '0001_initial_schema'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'review_scopes',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("external_scope_id", sa.Text(), nullable=False),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.UniqueConstraint('marketplace', 'external_scope_id'),
        sa.UniqueConstraint('id', 'marketplace'),
        sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
    )
    op.create_table(
        'review_scope_members',
        sa.Column("scope_id", sa.Uuid(), primary_key=True),
        sa.Column("review_id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['scope_id', 'marketplace'], ['review_scopes.id', 'review_scopes.marketplace']),
        sa.ForeignKeyConstraint(['review_id', 'marketplace'], ['reviews.id', 'reviews.marketplace']),
    )
    op.create_table(
        'discovery_cache',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("cache_key", sa.Text(), nullable=False),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("input_type", sa.Text(), nullable=False),
        sa.Column("input_value", sa.Text(), nullable=False),
        sa.Column("card_sort", sa.Text(), nullable=False),
        sa.Column("adapter_version", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exhausted", sa.Boolean(), nullable=False),
        sa.UniqueConstraint('cache_key'),
        sa.CheckConstraint("marketplace IN ('wb', 'ozon')", name='marketplace_valid'),
    )
    op.create_table(
        'discovery_cache_items',
        sa.Column("cache_id", sa.Uuid(), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['cache_id'], ['discovery_cache.id'], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
        sa.UniqueConstraint('cache_id', 'card_id'),
        sa.CheckConstraint('position >= 0', name='position_valid'),
    )
    op.create_table(
        'collection_states',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope_id", sa.Uuid(), nullable=False),
        sa.Column("coverage_key", sa.Text(), nullable=False),
        sa.Column("review_sort", sa.Text(), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("covered_count", sa.Integer(), nullable=False),
        sa.Column("exhausted", sa.Boolean(), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['scope_id'], ['review_scopes.id']),
        sa.UniqueConstraint('scope_id', 'coverage_key'),
        sa.CheckConstraint('covered_count >= 0', name='covered_count_valid'),
    )
    op.create_table(
        'collection_items',
        sa.Column("state_id", sa.Uuid(), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("review_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['state_id'], ['collection_states.id'], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(['review_id'], ['reviews.id']),
        sa.UniqueConstraint('state_id', 'review_id'),
        sa.CheckConstraint('position >= 0', name='position_valid'),
    )
    op.create_table(
        'collection_checkpoints',
        sa.Column("state_id", sa.Uuid(), primary_key=True),
        sa.Column("pagination_kind", sa.Text(), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=True),
        sa.Column("newest_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("oldest_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("boundary_ids", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['state_id'], ['collection_states.id'], ondelete="CASCADE"),
    )
    op.create_index("ix_review_scopes_card_id", 'review_scopes', ['card_id'])
    op.create_index("ix_review_scope_members_review_id", 'review_scope_members', ['review_id'])
    op.create_index("ix_discovery_cache_items_card_id", 'discovery_cache_items', ['card_id'])
    op.create_index("ix_collection_items_review_id", 'collection_items', ['review_id'])


def downgrade() -> None:
    op.drop_table('collection_checkpoints')
    op.drop_table('collection_items')
    op.drop_table('collection_states')
    op.drop_table('discovery_cache_items')
    op.drop_table('discovery_cache')
    op.drop_table('review_scope_members')
    op.drop_table('review_scopes')
