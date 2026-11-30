import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0001_initial_schema'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
            RAISE EXCEPTION 'pgvector extension must be initialized by administrator';
        END IF;
    END $$""")
    op.create_table(
        'cards',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("external_card_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("identity_kind", sa.Text(), nullable=False),
        sa.Column("brand", sa.Text(), nullable=True),
        sa.Column("category_external_id", sa.Text(), nullable=True),
        sa.Column("seller_external_id", sa.Text(), nullable=True),
        sa.Column("source_rating", sa.Float()),
        sa.Column("source_review_count", sa.Integer(), nullable=True),
        sa.Column("metadata_version", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_metadata_fetch_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('marketplace', 'external_card_id'),
        sa.UniqueConstraint('id', 'marketplace'),
        sa.CheckConstraint("marketplace IN ('wb', 'ozon')", name='marketplace_valid'),
        sa.CheckConstraint('source_rating BETWEEN 0 AND 5', name='source_rating_valid'),
        sa.CheckConstraint('source_review_count >= 0', name='source_count_valid'),
    )
    op.create_table(
        'card_aliases',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("alias_kind", sa.Text(), nullable=False),
        sa.Column("alias_value", sa.Text(), nullable=False),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.UniqueConstraint('marketplace', 'alias_kind', 'alias_value'),
        sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
    )
    op.create_table(
        'card_metadata_revisions',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("metadata_version", sa.Integer(), nullable=False),
        sa.Column("metadata_payload", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
        sa.UniqueConstraint('card_id', 'metadata_version'),
    )
    op.create_table(
        'variants',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("external_variant_id", sa.Text(), nullable=False),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("external_product_id", sa.Text(), nullable=True),
        sa.Column("brand", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column("manufacturer_code", sa.Text(), nullable=True),
        sa.Column("color", sa.Text(), nullable=True),
        sa.Column("size", sa.Text(), nullable=True),
        sa.Column("attributes", postgresql.JSONB(), nullable=False),
        sa.Column("identity_granularity", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('marketplace', 'external_variant_id'),
        sa.UniqueConstraint('id', 'marketplace'),
        sa.UniqueConstraint('id', 'card_id', 'marketplace'),
        sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
    )
    op.create_table(
        'variant_membership_history',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("variant_id", sa.Uuid(), nullable=False),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['variant_id'], ['variants.id']),
        sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
    )
    op.create_table(
        'reviews',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.Text(), nullable=False),
        sa.Column("external_review_id", sa.Text(), nullable=False),
        sa.Column("identity_quality", sa.Text(), nullable=False),
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("variant_id", sa.Uuid(), nullable=True),
        sa.Column("current_revision_id", sa.Uuid(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_deleted", sa.Boolean(), nullable=False),
        sa.UniqueConstraint('marketplace', 'external_review_id'),
        sa.UniqueConstraint('id', 'marketplace'),
        sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
        sa.ForeignKeyConstraint(['variant_id', 'card_id', 'marketplace'], ['variants.id', 'variants.card_id', 'variants.marketplace'], deferrable=True, initially="DEFERRED"),
    )
    op.create_table(
        'review_revisions',
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("card_id_at_collection", sa.Uuid(), nullable=False),
        sa.Column("variant_id_at_collection", sa.Uuid(), nullable=True),
        sa.Column("rating", sa.SmallInteger()),
        sa.Column("text_original", sa.Text(), nullable=True),
        sa.Column("text_normalized", sa.Text(), nullable=True),
        sa.Column("text_lexical", sa.Text(), nullable=True),
        sa.Column("text_hash", sa.Text(), nullable=True),
        sa.Column("author_key", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("has_photo", sa.Boolean(), nullable=True),
        sa.Column("photo_count", sa.Integer(), nullable=True),
        sa.Column("has_video", sa.Boolean(), nullable=True),
        sa.Column("video_count", sa.Integer(), nullable=True),
        sa.Column("verified_purchase", sa.Boolean(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("normalization_version", sa.Text(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['review_id'], ['reviews.id']),
        sa.ForeignKeyConstraint(['card_id_at_collection'], ['cards.id']),
        sa.ForeignKeyConstraint(['variant_id_at_collection'], ['variants.id']),
        sa.UniqueConstraint('review_id', 'revision_number'),
        sa.UniqueConstraint('review_id', 'id'),
        sa.CheckConstraint('revision_number > 0', name='revision_positive'),
        sa.CheckConstraint('rating BETWEEN 1 AND 5', name='rating_valid'),
        sa.CheckConstraint('photo_count >= 0 AND video_count >= 0', name='media_count_valid'),
    )
    op.create_foreign_key(
        "fk_reviews_current_revision", "reviews", "review_revisions",
        ["id", "current_revision_id"], ["review_id", "id"],
        deferrable=True, initially="DEFERRED",
    )
    op.create_index("ix_variants_card_id", 'variants', ['card_id'])
    op.create_index("ix_card_aliases_card_id", 'card_aliases', ['card_id'])
    op.create_index("ix_variant_membership_history_variant_id", 'variant_membership_history', ['variant_id'])
    op.create_index("ix_variant_membership_history_card_id", 'variant_membership_history', ['card_id'])
    op.create_index("ix_reviews_card_id", 'reviews', ['card_id'])
    op.create_index("ix_reviews_variant_id", 'reviews', ['variant_id'])
    op.create_index("ix_review_revisions_text_hash", 'review_revisions', ['text_hash'])
    op.create_index("ix_review_revisions_card_id_at_collection_published_at", 'review_revisions', ['card_id_at_collection', 'published_at'])
    op.create_index("ix_review_revisions_variant_id_at_collection", 'review_revisions', ['variant_id_at_collection'])


def downgrade() -> None:
    op.drop_constraint("fk_reviews_current_revision", "reviews", type_="foreignkey")
    op.drop_table('review_revisions')
    op.drop_table('reviews')
    op.drop_table('variant_membership_history')
    op.drop_table('variants')
    op.drop_table('card_metadata_revisions')
    op.drop_table('card_aliases')
    op.drop_table('cards')
