import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import registry

metadata = sa.MetaData(naming_convention={
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
})

mapper_registry = registry(metadata=metadata)

review_feedback = sa.Table(
    "review_feedback", metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("revision_id", sa.Uuid(), nullable=False),
    sa.Column("product_sku", sa.BigInteger(), nullable=False, index=True),
    sa.Column("review_text", sa.Text(), nullable=False),
    sa.Column("model_version", sa.Text(), nullable=False),
    sa.Column("rejected_metric", sa.Text(), nullable=False),
    sa.Column("model_labels", postgresql.JSONB(), nullable=False),
    sa.Column("uncertain_heads", postgresql.JSONB(), nullable=False),
    sa.Column("user_labels", postgresql.JSONB(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.CheckConstraint("product_sku > 0", name="product_sku_positive"),
)

cards = sa.Table(
    'cards', metadata,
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
    sa.CheckConstraint("marketplace ~ '^[a-z][a-z0-9_-]{0,62}$'", name='marketplace_valid'),
    sa.CheckConstraint('source_rating BETWEEN 0 AND 5', name='source_rating_valid'),
    sa.CheckConstraint('source_review_count >= 0', name='source_count_valid'),
)

card_aliases = sa.Table(
    'card_aliases', metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("marketplace", sa.Text(), nullable=False),
    sa.Column("alias_kind", sa.Text(), nullable=False),
    sa.Column("alias_value", sa.Text(), nullable=False),
    sa.Column("card_id", sa.Uuid(), nullable=False),
    sa.UniqueConstraint('marketplace', 'alias_kind', 'alias_value'),
    sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
)

card_metadata_revisions = sa.Table(
    'card_metadata_revisions', metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("card_id", sa.Uuid(), nullable=False),
    sa.Column("metadata_version", sa.Integer(), nullable=False),
    sa.Column("metadata_payload", postgresql.JSONB(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
    sa.UniqueConstraint('card_id', 'metadata_version'),
)

variants = sa.Table(
    'variants', metadata,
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

variant_membership_history = sa.Table(
    'variant_membership_history', metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("variant_id", sa.Uuid(), nullable=False),
    sa.Column("card_id", sa.Uuid(), nullable=False),
    sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
    sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['variant_id'], ['variants.id']),
    sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
)

reviews = sa.Table(
    'reviews', metadata,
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

review_revisions = sa.Table(
    'review_revisions', metadata,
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

review_scopes = sa.Table(
    'review_scopes', metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("marketplace", sa.Text(), nullable=False),
    sa.Column("external_scope_id", sa.Text(), nullable=False),
    sa.Column("card_id", sa.Uuid(), nullable=False),
    sa.UniqueConstraint('marketplace', 'external_scope_id'),
    sa.UniqueConstraint('id', 'marketplace'),
    sa.ForeignKeyConstraint(['card_id', 'marketplace'], ['cards.id', 'cards.marketplace']),
)

review_scope_members = sa.Table(
    'review_scope_members', metadata,
    sa.Column("scope_id", sa.Uuid(), primary_key=True),
    sa.Column("review_id", sa.Uuid(), primary_key=True),
    sa.Column("marketplace", sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['scope_id', 'marketplace'], ['review_scopes.id', 'review_scopes.marketplace']),
    sa.ForeignKeyConstraint(['review_id', 'marketplace'], ['reviews.id', 'reviews.marketplace']),
)

discovery_cache = sa.Table(
    'discovery_cache', metadata,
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
    sa.CheckConstraint("marketplace ~ '^[a-z][a-z0-9_-]{0,62}$'", name='marketplace_valid'),
)

discovery_cache_items = sa.Table(
    'discovery_cache_items', metadata,
    sa.Column("cache_id", sa.Uuid(), primary_key=True),
    sa.Column("position", sa.Integer(), primary_key=True),
    sa.Column("card_id", sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['cache_id'], ['discovery_cache.id'], ondelete="CASCADE"),
    sa.ForeignKeyConstraint(['card_id'], ['cards.id']),
    sa.UniqueConstraint('cache_id', 'card_id'),
    sa.CheckConstraint('position >= 0', name='position_valid'),
)

collection_states = sa.Table(
    'collection_states', metadata,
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

collection_items = sa.Table(
    'collection_items', metadata,
    sa.Column("state_id", sa.Uuid(), primary_key=True),
    sa.Column("position", sa.Integer(), primary_key=True),
    sa.Column("review_id", sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['state_id'], ['collection_states.id'], ondelete="CASCADE"),
    sa.ForeignKeyConstraint(['review_id'], ['reviews.id']),
    sa.UniqueConstraint('state_id', 'review_id'),
    sa.CheckConstraint('position >= 0', name='position_valid'),
)

collection_checkpoints = sa.Table(
    'collection_checkpoints', metadata,
    sa.Column("state_id", sa.Uuid(), primary_key=True),
    sa.Column("pagination_kind", sa.Text(), nullable=False),
    sa.Column("cursor", sa.Text(), nullable=True),
    sa.Column("newest_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("oldest_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("boundary_ids", postgresql.JSONB(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['state_id'], ['collection_states.id'], ondelete="CASCADE"),
)

reviews.append_constraint(sa.ForeignKeyConstraint(
    ["id", "current_revision_id"], ["review_revisions.review_id", "review_revisions.id"],
    name="fk_reviews_current_revision", use_alter=True, deferrable=True, initially="DEFERRED",
))

sa.Index("ix_variants_card_id", variants.c.card_id)
sa.Index("ix_card_aliases_card_id", card_aliases.c.card_id)
sa.Index("ix_variant_membership_history_variant_id", variant_membership_history.c.variant_id)
sa.Index("ix_variant_membership_history_card_id", variant_membership_history.c.card_id)
sa.Index("ix_reviews_card_id", reviews.c.card_id)
sa.Index("ix_reviews_variant_id", reviews.c.variant_id)
sa.Index("ix_review_revisions_text_hash", review_revisions.c.text_hash)
sa.Index("ix_review_revisions_card_id_at_collection_published_at", review_revisions.c.card_id_at_collection, review_revisions.c.published_at)
sa.Index("ix_review_revisions_variant_id_at_collection", review_revisions.c.variant_id_at_collection)
sa.Index("ix_review_scopes_card_id", review_scopes.c.card_id)
sa.Index("ix_review_scope_members_review_id", review_scope_members.c.review_id)
sa.Index("ix_discovery_cache_items_card_id", discovery_cache_items.c.card_id)
sa.Index("ix_collection_items_review_id", collection_items.c.review_id)

@mapper_registry.mapped
class CardRow:
    __table__ = cards


@mapper_registry.mapped
class VariantRow:
    __table__ = variants


@mapper_registry.mapped
class ReviewRow:
    __table__ = reviews


@mapper_registry.mapped
class ReviewRevisionRow:
    __table__ = review_revisions
