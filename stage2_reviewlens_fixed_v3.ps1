# ReviewLens stage 2: PostgreSQL, pgvector, migrations, repositories, cache and tests.
# Windows PowerShell 5.1 / PowerShell 7. No Docker start, database migration or data deletion.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$SkipChecks,
    [switch]$AcceptCliReplacement
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath (Join-Path $Root 'src/reviewlens/cli/app.py') -PathType Leaf)) {
    throw 'ReviewLens stage 1 scaffold not found. Run stage1_reviewlens.ps1 first.'
}
if (-not (Test-Path -LiteralPath (Join-Path $Root '.gitignore') -PathType Leaf)) {
    throw 'Missing .gitignore. Run init_project.ps1 first.'
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing. Run install_dependencies.ps1 first.'
}
$files = [ordered]@{}
$files['src/reviewlens/config/schemas.py'] = @'
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from reviewlens.domain.enums import (
    AnalysisProfile,
    CacheMode,
    CardSort,
    Marketplace,
    ReviewSort,
)


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AppConfig(ConfigModel):
    app_version: str = Field(min_length=1)
    algorithm_version: str = Field(min_length=1)
    normalization_version: str = Field(min_length=1)
    grouping_version: str = Field(min_length=1)
    var_dir: Path


class DatabaseConfig(ConfigModel):
    host: Literal["127.0.0.1", "localhost"]
    port: int = Field(ge=1, le=65535)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    user: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    migration_user: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    test_port: int = Field(ge=1, le=65535)
    test_name: str = Field(pattern=r"^[a-z][a-z0-9_]*_test$")
    test_user: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    test_migration_user: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    connect_timeout_seconds: int = Field(gt=0)

    @model_validator(mode="after")
    def check_isolation(self) -> Self:
        roles = {self.user, self.migration_user, self.test_user, self.test_migration_user}
        if self.port == self.test_port or self.name == self.test_name:
            raise ValueError("Test database must be isolated")
        if len(roles) != 4 or "postgres" in roles:
            raise ValueError("Application and migration roles must be distinct and non-admin")
        return self

    pool_size: int = Field(gt=0)
    max_overflow: int = Field(ge=0)
    pool_timeout_seconds: float = Field(gt=0)


class LimitsConfig(ConfigModel):
    default_cards: int = Field(gt=0)
    max_cards: int = Field(gt=0)
    default_reviews: int = Field(gt=0)
    max_reviews: int = Field(gt=0)
    default_min_reviews: int = Field(gt=0)

    @model_validator(mode="after")
    def check_defaults(self) -> Self:
        if self.default_cards > self.max_cards:
            raise ValueError("default_cards exceeds max_cards")
        if not self.default_min_reviews <= self.default_reviews <= self.max_reviews:
            raise ValueError("Invalid default review limits")
        return self


class ConcurrencyConfig(ConfigModel):
    max_marketplaces: int = Field(ge=1, le=len(Marketplace))
    max_cards_per_marketplace: int = Field(gt=0)


class PaginationConfig(ConfigModel):
    max_pages_per_scope: int = Field(gt=0)
    incremental_overlap_pages: int = Field(gt=0)


class SortingConfig(ConfigModel):
    default_card_sort: CardSort
    default_review_sort: ReviewSort


class TimeoutConfig(ConfigModel):
    connect_seconds: float = Field(gt=0)
    read_seconds: float = Field(gt=0)


class RetryConfig(ConfigModel):
    max_attempts: int = Field(gt=0)
    base_delay_seconds: float = Field(gt=0)
    max_delay_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def check_delay(self) -> Self:
        if self.base_delay_seconds > self.max_delay_seconds:
            raise ValueError("Invalid retry delay range")
        return self


class CollectionConfig(ConfigModel):
    limits: LimitsConfig
    concurrency: ConcurrencyConfig
    pagination: PaginationConfig
    sorting: SortingConfig
    timeouts: TimeoutConfig
    retry: RetryConfig


class CacheConfig(ConfigModel):
    default_mode: CacheMode
    discovery_ttl_hours: float = Field(gt=0)
    card_metadata_ttl_hours: float = Field(gt=0)
    reviews_ttl_hours: float = Field(gt=0)
    empty_result_ttl_minutes: float = Field(gt=0)
    allow_stale_on_error: bool
    stale_data_requires_warning: Literal[True]
    analysis_cache_enabled: bool
    embedding_cache_enabled: bool


class GroupingConfig(ConfigModel):
    unknown_policy: Literal["separate"]
    ambiguous_policy: Literal["block", "limited"]
    variable_attributes: tuple[str, ...]
    model_attributes: tuple[str, ...]
    category_rules: dict[str, dict[str, str]]


class NearDuplicatesConfig(ConfigModel):
    simhash_bits: int = Field(gt=0)
    max_hamming_distance: int = Field(ge=0)
    minhash_permutations: int = Field(gt=0)
    jaccard_threshold: float = Field(ge=0, le=1)
    character_ngram: int = Field(gt=0)
    min_informative_tokens: int = Field(gt=0)
    min_cluster_size: int = Field(ge=2)

    @model_validator(mode="after")
    def check_distance(self) -> Self:
        if self.max_hamming_distance > self.simhash_bits:
            raise ValueError("Hamming distance exceeds bit count")
        return self


class AnalysisConfig(ConfigModel):
    default_profile: AnalysisProfile
    timezone: str = Field(min_length=1)
    short_text_max_tokens: int = Field(gt=0)
    min_temporal_days: int = Field(gt=0)
    zero_mad_min_absolute_deviation: int = Field(gt=0)
    near_duplicates: NearDuplicatesConfig


class Threshold(ConfigModel):
    low: float
    high: float

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.low >= self.high:
            raise ValueError("Threshold low must be below high")
        return self


class ScoringConfig(ConfigModel):
    weights: dict[str, float]
    review_weights: dict[str, float]
    thresholds: dict[str, Threshold]
    min_feature_coverage: float = Field(ge=0, le=1)
    min_independent_feature_groups: int = Field(gt=0)
    min_confidence: float = Field(ge=0, le=1)
    target_sample_size: int = Field(gt=0)
    score_boundaries: tuple[float, float, float]

    @model_validator(mode="after")
    def check_weights(self) -> Self:
        from math import isclose

        expected = {"text_similarity", "temporal", "combined", "text_form",
                    "rating", "author", "media"}
        review_expected = {"cluster", "temporal", "combined", "author"}
        if self.weights.keys() != expected or self.review_weights.keys() != review_expected:
            raise ValueError("Unknown or missing scoring families")
        required_thresholds = {"exact_duplicate_ratio", "near_duplicate_ratio", "semantic_cluster_ratio",
                               "short_review_ratio", "five_star_ratio", "burst_strength",
                               "burst_ratio", "duplicate_burst_ratio"}
        if self.thresholds.keys() != required_thresholds:
            raise ValueError("Unknown or missing scoring thresholds")
        for weights in (self.weights, self.review_weights):
            if any(not 0 <= v <= 1 for v in weights.values()) or not isclose(sum(weights.values()), 1):
                raise ValueError("Weights must be nonnegative and sum to one")
        a, b, c = self.score_boundaries
        if not 0 < a < b < c < 100:
            raise ValueError("Score boundaries must be ordered within 0..100")
        return self


class ModelConfig(ConfigModel):
    name: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    dimensions: int = Field(gt=0)
    device: Literal["cpu"]
    normalize_embeddings: bool
    batch_size: int = Field(gt=0)
    trust_remote_code: Literal[False]


class ClusteringConfig(ConfigModel):
    method: Literal["agglomerative"]
    linkage: Literal["complete"]
    similarity_threshold: float = Field(ge=0, le=1)
    min_cluster_size: int = Field(ge=2)


class SemanticLimits(ConfigModel):
    max_reviews: int = Field(gt=0)
    min_informative_tokens: int = Field(gt=0)


class SemanticConfig(ConfigModel):
    enabled: bool
    model: ModelConfig
    clustering: ClusteringConfig
    limits: SemanticLimits

    @model_validator(mode="after")
    def check_revision(self) -> Self:
        if self.enabled and self.model.revision == "REQUIRED_PINNED_REVISION":
            raise ValueError("Pin model revision before enabling semantic analysis")
        return self


class LoggingConfig(ConfigModel):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    max_bytes: int = Field(gt=0)
    backup_count: int = Field(ge=0)


class SourceConfig(ConfigModel):
    mode: Literal["synthetic", "mock", "official", "public"]
    base_urls: dict[str, str]
    endpoints: dict[str, str]
    allowed_hosts: tuple[str, ...]
    selectors: dict[str, str]
    field_mapping: dict[str, str]
    pagination: dict[str, str]
    supported_card_sorts: tuple[CardSort, ...]
    supported_review_sorts: tuple[ReviewSort, ...]

    @model_validator(mode="after")
    def check_live(self) -> Self:
        if self.mode in {"official", "public"} and not (
            self.base_urls and self.allowed_hosts and self.field_mapping
            and (self.endpoints or self.selectors)
        ):
            raise ValueError("Live source requires validated source mapping")
        return self


class NetworkConfig(ConfigModel):
    requests_per_second: float = Field(gt=0)
    max_concurrent_requests: int = Field(gt=0)
    connect_timeout_seconds: float = Field(gt=0)
    read_timeout_seconds: float = Field(gt=0)


class BrowserConfig(ConfigModel):
    enabled: bool
    headless: bool
    navigation_timeout_seconds: float = Field(gt=0)


class MarketplaceConfig(ConfigModel):
    code: Marketplace
    enabled: bool
    adapter_version: str = Field(min_length=1)
    source: SourceConfig
    network: NetworkConfig
    browser: BrowserConfig


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="REVIEWLENS_", env_nested_delimiter="__", extra="ignore", frozen=True
    )
    app: AppConfig
    database: DatabaseConfig
    collection: CollectionConfig
    cache: CacheConfig
    grouping: GroupingConfig
    analysis: AnalysisConfig
    scoring: ScoringConfig
    semantic: SemanticConfig
    logging: LoggingConfig
    wb: MarketplaceConfig
    ozon: MarketplaceConfig

    @classmethod
    def settings_customise_sources(
        cls, settings_cls: type[BaseSettings], init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource, dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return env_settings, dotenv_settings, init_settings

    @model_validator(mode="after")
    def check_marketplaces(self) -> Self:
        if self.wb.code != Marketplace.WB or self.ozon.code != Marketplace.OZON:
            raise ValueError("Marketplace configuration mismatch")
        return self


class Secrets(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REVIEWLENS_", extra="ignore", frozen=True)
    db_password: SecretStr | None = None
    db_migration_password: SecretStr | None = None
    db_admin_password: SecretStr | None = None
    test_db_password: SecretStr | None = None
    test_db_migration_password: SecretStr | None = None
    test_db_admin_password: SecretStr | None = None
    wb_api_token: SecretStr | None = None
    ozon_api_token: SecretStr | None = None
    ozon_client_id: SecretStr | None = None
    author_hmac_secret: SecretStr | None = None
'@
$files['config/database.yaml.example'] = @'
host: 127.0.0.1
port: 15432
name: reviewlens
user: reviewlens_app
migration_user: reviewlens_migrate
test_port: 15433
test_name: reviewlens_test
test_user: reviewlens_test_app
test_migration_user: reviewlens_test_migrate
connect_timeout_seconds: 10
pool_size: 5
max_overflow: 5
pool_timeout_seconds: 30
'@
$files['config/database.yaml'] = @'
host: 127.0.0.1
port: 15432
name: reviewlens
user: reviewlens_app
migration_user: reviewlens_migrate
test_port: 15433
test_name: reviewlens_test
test_user: reviewlens_test_app
test_migration_user: reviewlens_test_migrate
connect_timeout_seconds: 10
pool_size: 5
max_overflow: 5
pool_timeout_seconds: 30
'@
$files['.env.example'] = @'
# Copy to .env and fill separate strong passwords before starting PostgreSQL.
REVIEWLENS_DB_PASSWORD=
REVIEWLENS_DB_MIGRATION_PASSWORD=
REVIEWLENS_DB_ADMIN_PASSWORD=
REVIEWLENS_TEST_DB_PASSWORD=
REVIEWLENS_TEST_DB_MIGRATION_PASSWORD=
REVIEWLENS_TEST_DB_ADMIN_PASSWORD=
REVIEWLENS_WB_API_TOKEN=
REVIEWLENS_OZON_API_TOKEN=
REVIEWLENS_OZON_CLIENT_ID=
REVIEWLENS_AUTHOR_HMAC_SECRET=
# Example non-secret override:
# REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS=10
'@
$files['compose.yaml.example'] = @'
services:
  postgres:
    image: pgvector/pgvector:0.8.7-pg16-bookworm
    environment:
      POSTGRES_DB: ${REVIEWLENS_DATABASE__NAME:-reviewlens}
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${REVIEWLENS_DB_ADMIN_PASSWORD:-}
      RL_APP_USER: ${REVIEWLENS_DATABASE__USER:-reviewlens_app}
      RL_APP_PASSWORD: ${REVIEWLENS_DB_PASSWORD:-}
      RL_MIGRATION_USER: ${REVIEWLENS_DATABASE__MIGRATION_USER:-reviewlens_migrate}
      RL_MIGRATION_PASSWORD: ${REVIEWLENS_DB_MIGRATION_PASSWORD:-}
    ports:
      - "127.0.0.1:${REVIEWLENS_DATABASE__PORT:-15432}:15432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./scripts/postgres/init_roles.sql:/docker-entrypoint-initdb.d/01_roles.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U postgres -d $$POSTGRES_DB"]
      interval: 5s
      timeout: 5s
      retries: 20
    restart: unless-stopped
  postgres-test:
    profiles: [test]
    image: pgvector/pgvector:0.8.7-pg16-bookworm
    environment:
      POSTGRES_DB: ${REVIEWLENS_DATABASE__TEST_NAME:-reviewlens_test}
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${REVIEWLENS_TEST_DB_ADMIN_PASSWORD:-}
      RL_APP_USER: ${REVIEWLENS_DATABASE__TEST_USER:-reviewlens_test_app}
      RL_APP_PASSWORD: ${REVIEWLENS_TEST_DB_PASSWORD:-}
      RL_MIGRATION_USER: ${REVIEWLENS_DATABASE__TEST_MIGRATION_USER:-reviewlens_test_migrate}
      RL_MIGRATION_PASSWORD: ${REVIEWLENS_TEST_DB_MIGRATION_PASSWORD:-}
    ports:
      - "127.0.0.1:${REVIEWLENS_DATABASE__TEST_PORT:-15433}:15432"
    volumes:
      - postgres_test_data:/var/lib/postgresql/data
      - ./scripts/postgres/init_roles.sql:/docker-entrypoint-initdb.d/01_roles.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U postgres -d $$POSTGRES_DB"]
      interval: 5s
      timeout: 5s
      retries: 20
volumes:
  postgres_data:
  postgres_test_data:
'@
$files['compose.yaml'] = @'
services:
  postgres:
    image: pgvector/pgvector:0.8.7-pg16-bookworm
    environment:
      POSTGRES_DB: ${REVIEWLENS_DATABASE__NAME:-reviewlens}
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${REVIEWLENS_DB_ADMIN_PASSWORD:-}
      RL_APP_USER: ${REVIEWLENS_DATABASE__USER:-reviewlens_app}
      RL_APP_PASSWORD: ${REVIEWLENS_DB_PASSWORD:-}
      RL_MIGRATION_USER: ${REVIEWLENS_DATABASE__MIGRATION_USER:-reviewlens_migrate}
      RL_MIGRATION_PASSWORD: ${REVIEWLENS_DB_MIGRATION_PASSWORD:-}
    ports:
      - "127.0.0.1:${REVIEWLENS_DATABASE__PORT:-15432}:15432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./scripts/postgres/init_roles.sql:/docker-entrypoint-initdb.d/01_roles.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U postgres -d $$POSTGRES_DB"]
      interval: 5s
      timeout: 5s
      retries: 20
    restart: unless-stopped
  postgres-test:
    profiles: [test]
    image: pgvector/pgvector:0.8.7-pg16-bookworm
    environment:
      POSTGRES_DB: ${REVIEWLENS_DATABASE__TEST_NAME:-reviewlens_test}
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${REVIEWLENS_TEST_DB_ADMIN_PASSWORD:-}
      RL_APP_USER: ${REVIEWLENS_DATABASE__TEST_USER:-reviewlens_test_app}
      RL_APP_PASSWORD: ${REVIEWLENS_TEST_DB_PASSWORD:-}
      RL_MIGRATION_USER: ${REVIEWLENS_DATABASE__TEST_MIGRATION_USER:-reviewlens_test_migrate}
      RL_MIGRATION_PASSWORD: ${REVIEWLENS_TEST_DB_MIGRATION_PASSWORD:-}
    ports:
      - "127.0.0.1:${REVIEWLENS_DATABASE__TEST_PORT:-15433}:15432"
    volumes:
      - postgres_test_data:/var/lib/postgresql/data
      - ./scripts/postgres/init_roles.sql:/docker-entrypoint-initdb.d/01_roles.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U postgres -d $$POSTGRES_DB"]
      interval: 5s
      timeout: 5s
      retries: 20
volumes:
  postgres_data:
  postgres_test_data:
'@
$files['scripts/postgres/init_roles.sql'] = @'
\set ON_ERROR_STOP on
\getenv app_user RL_APP_USER
\getenv app_password RL_APP_PASSWORD
\getenv migration_user RL_MIGRATION_USER
\getenv migration_password RL_MIGRATION_PASSWORD
\getenv admin_password POSTGRES_PASSWORD
-- Fail closed: blank or reused credentials are not accepted.
SELECT (length(:'app_password') > 0 AND length(:'migration_password') > 0
    AND :'app_password' <> :'migration_password' AND :'app_password' <> :'admin_password'
    AND :'migration_password' <> :'admin_password' AND :'app_user' <> :'migration_user'
    AND :'app_user' <> 'postgres' AND :'migration_user' <> 'postgres') AS valid_credentials \gset
\if :valid_credentials
\else
    \echo 'Database passwords must be nonempty and distinct; run db preflight.'
    SELECT 1 / 0;
\endif
CREATE EXTENSION IF NOT EXISTS vector;
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'migration_user', :'migration_password') \gexec
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'app_user', :'app_password') \gexec
SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, %I', current_database(), :'app_user', :'migration_user') \gexec
SELECT format('ALTER SCHEMA public OWNER TO %I', :'migration_user') \gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'app_user') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I', :'migration_user', :'app_user') \gexec
'@
$files['alembic.ini.example'] = @'
[alembic]
script_location = %(here)s/migrations
prepend_sys_path = %(here)s/src
'@
$files['alembic.ini'] = @'
[alembic]
script_location = %(here)s/migrations
prepend_sys_path = %(here)s/src
'@
$files['src/reviewlens/storage/database.py'] = @'
from pathlib import Path
from typing import Literal

from sqlalchemy import URL, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.engine import Engine

from reviewlens.config.loader import load_secrets, load_settings
from reviewlens.domain.exceptions import ConfigurationError

Target = Literal["main", "test"]


def database_url(root: Path, *, target: Target = "main", migration: bool = False) -> URL:
    config = load_settings(root).database
    secrets = load_secrets(root)
    if target not in ("main", "test"):
        raise ConfigurationError("Invalid database target")
    if target == "test":
        port, name = config.test_port, config.test_name
        user = config.test_migration_user if migration else config.test_user
        password = secrets.test_db_migration_password if migration else secrets.test_db_password
    else:
        port, name = config.port, config.name
        user = config.migration_user if migration else config.user
        password = secrets.db_migration_password if migration else secrets.db_password
    if password is None or not password.get_secret_value().strip():
        raise ConfigurationError("Database password missing; configure .env")
    return URL.create("postgresql+psycopg", username=user,
                      password=password.get_secret_value(), host=config.host,
                      port=port, database=name)


def create_database_engine(root: Path, *, target: Target = "main") -> AsyncEngine:
    config = load_settings(root).database
    return create_async_engine(database_url(root, target=target), pool_pre_ping=True,
                               pool_size=config.pool_size, max_overflow=config.max_overflow,
                               pool_timeout=config.pool_timeout_seconds, hide_parameters=True,
                               connect_args={"connect_timeout": config.connect_timeout_seconds})


def create_migration_engine(root: Path, target: Target) -> Engine:
    from sqlalchemy.pool import NullPool

    config = load_settings(root).database
    return create_engine(database_url(root, target=target, migration=True), poolclass=NullPool,
                         hide_parameters=True,
                         connect_args={"connect_timeout": config.connect_timeout_seconds})
'@
$files['src/reviewlens/storage/session.py'] = @'
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
'@
$files['src/reviewlens/storage/models/schema.py'] = @'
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
    sa.CheckConstraint("marketplace IN ('wb', 'ozon')", name='marketplace_valid'),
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
    sa.CheckConstraint("marketplace IN ('wb', 'ozon')", name='marketplace_valid'),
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
'@
$files['migrations/versions/0001_initial_schema.py'] = @'
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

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
'@
$files['migrations/versions/0002_collection_cache.py'] = @'
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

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
'@
$files['migrations/env.py'] = @'
from pathlib import Path

from alembic import context
from sqlalchemy import inspect

from reviewlens.config.loader import load_settings
from reviewlens.storage.database import create_migration_engine
from reviewlens.storage.models.schema import metadata

config = context.config
root = Path(config.config_file_name or "alembic.ini").resolve().parent
requested = context.get_x_argument(as_dictionary=True).get("target", "main")
if requested not in ("main", "test"):
    raise RuntimeError("Use -x target=main or -x target=test")
if context.is_offline_mode():
    raise RuntimeError("Offline migration generation is not enabled")
engine = create_migration_engine(root, requested)
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
            # Only run when version table exists (downgrade to base may remove it).
            if inspect(connection).has_table("alembic_version"):
                settings = load_settings(root).database
                role = settings.test_user if requested == "test" else settings.user
                quoted_role = connection.dialect.identifier_preparer.quote(role)
                connection.exec_driver_sql(
                    f"REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {quoted_role}"
                )
finally:
    engine.dispose()
'@
$files['migrations/script.py.mako'] = @'
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
'@
$files['src/reviewlens/application/ports/repositories.py'] = @'
from dataclasses import dataclass
from typing import Protocol

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.value_objects import CardIdentity


@dataclass(frozen=True, slots=True)
class WriteResult:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0


class CardRepository(Protocol):
    async def get(self, identity: CardIdentity) -> Card | None: ...
    async def upsert(self, card: Card) -> Card: ...


class VariantRepository(Protocol):
    async def upsert_many(self, variants: tuple[Variant, ...]) -> tuple[Variant, ...]: ...


class ReviewRepository(Protocol):
    async def upsert_many(self, reviews: tuple[tuple[Review, ReviewRevision], ...]) -> WriteResult: ...
'@
$files['src/reviewlens/application/ports/unit_of_work.py'] = @'
from typing import Protocol, Self

from reviewlens.application.ports.repositories import CardRepository, ReviewRepository, VariantRepository


class UnitOfWork(Protocol):
    @property
    def cards(self) -> CardRepository: ...
    @property
    def variants(self) -> VariantRepository: ...
    @property
    def reviews(self) -> ReviewRepository: ...
    async def __aenter__(self) -> Self: ...
    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None: ...
    async def commit(self) -> None: ...
'@
$files['src/reviewlens/storage/repositories/catalog.py'] = @'
from dataclasses import asdict, replace
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import IdentityKind, Marketplace
from reviewlens.domain.value_objects import CardIdentity, utc_now
from reviewlens.storage.models.schema import cards, card_metadata_revisions, variants, variant_membership_history


class SqlCardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, identity: CardIdentity) -> Card | None:
        row = (await self.session.execute(select(cards).where(
            cards.c.marketplace == identity.marketplace,
            cards.c.external_card_id == identity.external_card_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Card(identity, row.title, row.canonical_url, IdentityKind(row.identity_kind),
                    row.id, row.brand, row.category_external_id, row.seller_external_id,
                    row.source_rating, row.source_review_count, row.created_at)

    async def upsert(self, card: Card) -> Card:
        values = asdict(card)
        del values["identity"]
        values.update(marketplace=card.identity.marketplace,
                      external_card_id=card.identity.external_card_id,
                      metadata_version=1, active=True, updated_at=utc_now(),
                      last_metadata_fetch_at=utc_now())
        statement = insert(cards).values(**values).on_conflict_do_nothing(
            index_elements=[cards.c.marketplace, cards.c.external_card_id]
        ).returning(cards.c.id)
        new = (await self.session.execute(statement)).scalar_one_or_none()
        row = (await self.session.execute(select(cards).where(
            cards.c.marketplace == card.identity.marketplace,
            cards.c.external_card_id == card.identity.external_card_id,
        ).with_for_update())).mappings().one()
        fields = ("title", "canonical_url", "identity_kind", "brand", "category_external_id",
                  "seller_external_id", "source_rating", "source_review_count", "active")
        payload = {key: values[key] for key in fields}
        changed = new is not None or any(row[key] != value for key, value in payload.items())
        version = row.metadata_version + int(changed and new is None)
        await self.session.execute(update(cards).where(cards.c.id == row.id).values(
            **payload, metadata_version=version, updated_at=values["updated_at"],
            last_metadata_fetch_at=values["last_metadata_fetch_at"],
        ))
        if changed:
            await self.session.execute(insert(card_metadata_revisions).values(
                id=uuid4(), card_id=row.id, metadata_version=version,
                metadata_payload=payload, created_at=utc_now(),
            ))
        return replace(card, id=row.id, created_at=row.created_at)


class SqlVariantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_many(self, variants_to_write: tuple[Variant, ...]) -> tuple[Variant, ...]:
        result = []
        for variant in sorted(variants_to_write, key=lambda v: (v.marketplace, v.external_variant_id)):
            now = utc_now()
            values = asdict(variant)
            values.update(attributes={}, identity_granularity="source", active=True,
                          created_at=now, updated_at=now)
            statement = insert(variants).values(**values).on_conflict_do_nothing(
                index_elements=[variants.c.marketplace, variants.c.external_variant_id]
            ).returning(variants.c.id)
            new = (await self.session.execute(statement)).scalar_one_or_none()
            row = (await self.session.execute(select(variants).where(
                variants.c.marketplace == Marketplace(variant.marketplace),
                variants.c.external_variant_id == variant.external_variant_id,
            ).with_for_update())).mappings().one()
            # Changing Card is a grouping-stage operation; avoid breaking current Review links.
            if row.card_id != variant.card_id:
                raise ValueError("Variant membership changed; explicit regrouping required")
            mutable = {key: value for key, value in values.items()
                       if key not in {"id", "marketplace", "external_variant_id", "created_at",
                                      "attributes", "identity_granularity"}}
            await self.session.execute(update(variants).where(variants.c.id == row.id).values(**mutable))
            if new is not None:
                await self.session.execute(insert(variant_membership_history).values(
                    id=uuid4(), variant_id=row.id, card_id=variant.card_id, valid_from=now,
                ))
            result.append(replace(variant, id=row.id))
        return tuple(result)
'@
$files['src/reviewlens/storage/repositories/reviews.py'] = @'
from dataclasses import asdict
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.application.ports.repositories import WriteResult
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.value_objects import utc_now
from reviewlens.storage.models.schema import reviews, review_revisions


class SqlReviewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_many(self, items: tuple[tuple[Review, ReviewRevision], ...]) -> WriteResult:
        inserted = updated = unchanged = 0
        for review, revision in sorted(items, key=lambda pair: (
            pair[0].identity.marketplace, pair[0].identity.external_review_id,
        )):
            if (revision.review_id != review.id or revision.card_id_at_collection != review.card_id
                    or revision.variant_id_at_collection != review.variant_id):
                raise ValueError("Review and revision identity mismatch")
            now = utc_now()
            values = asdict(review)
            del values["identity"]
            values.update(marketplace=review.identity.marketplace,
                          external_review_id=review.identity.external_review_id,
                          current_revision_id=None, last_seen_at=now)
            statement = insert(reviews).values(**values).on_conflict_do_nothing(
                index_elements=[reviews.c.marketplace, reviews.c.external_review_id]
            ).returning(reviews.c.id)
            new = (await self.session.execute(statement)).scalar_one_or_none()
            row = (await self.session.execute(select(reviews).where(
                reviews.c.marketplace == review.identity.marketplace,
                reviews.c.external_review_id == review.identity.external_review_id,
            ).with_for_update())).mappings().one()
            current = None
            if row.current_revision_id is not None:
                current = (await self.session.execute(select(review_revisions).where(
                    review_revisions.c.id == row.current_revision_id,
                ))).mappings().one()
            revision_values = asdict(revision)
            # Compare actual analytical fields as well as the supplied content hash.
            semantic = {key: value for key, value in revision_values.items()
                        if key not in {"id", "review_id", "revision_number", "collected_at"}}
            changed = current is None or any(current[key] != value for key, value in semantic.items())
            revision_id = row.current_revision_id
            if changed:
                revision_id = uuid4()
                await self.session.execute(insert(review_revisions).values(
                    **semantic, id=revision_id, review_id=row.id,
                    revision_number=1 if current is None else current.revision_number + 1,
                    collected_at=revision.collected_at,
                ))
            await self.session.execute(update(reviews).where(reviews.c.id == row.id).values(
                card_id=review.card_id, variant_id=review.variant_id, current_revision_id=revision_id,
                identity_quality=review.identity_quality, last_seen_at=now,
                source_deleted=review.source_deleted,
            ))
            if new is not None:
                inserted += 1
            elif changed or row.source_deleted != review.source_deleted:
                updated += 1
            else:
                unchanged += 1
        return WriteResult(inserted, updated, unchanged)
'@
$files['src/reviewlens/cache/policy.py'] = @'
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import require_aware


class CacheDecision(StrEnum):
    HIT = "hit"
    REFRESH = "refresh"
    EXTEND = "extend"
    MISS = "miss"
    OFFLINE_MISS = "offline_miss"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class Coverage:
    last_success_at: datetime | None
    covered_count: int
    exhausted: bool
    complete: bool

    def __post_init__(self) -> None:
        require_aware(self.last_success_at)
        if self.covered_count < 0 or (self.exhausted and not self.complete):
            raise ValueError("Invalid coverage")
        if self.complete and self.last_success_at is None:
            raise ValueError("Complete coverage requires a successful fetch")


class CachePolicy:
    @staticmethod
    def evaluate(mode: CacheMode, state: Coverage | None, *, limit: int,
                 ttl: timedelta, now: datetime) -> CacheDecision:
        require_aware(now)
        if limit < 1 or ttl <= timedelta(0):
            raise ValueError("Invalid cache limit or TTL")
        covered = state is not None and state.complete and (
            state.covered_count >= limit or state.exhausted
        )
        fresh = False
        if state is not None and state.last_success_at is not None:
            require_aware(state.last_success_at)
            fresh = timedelta(0) <= now - state.last_success_at < ttl
        if mode in (CacheMode.OFFLINE, CacheMode.REANALYZE):
            if not covered:
                return CacheDecision.OFFLINE_MISS
            return CacheDecision.HIT if fresh else CacheDecision.STALE
        if state is None:
            return CacheDecision.MISS
        if mode == CacheMode.REFRESH or not fresh:
            return CacheDecision.REFRESH
        return CacheDecision.HIT if covered else CacheDecision.EXTEND
'@
$files['src/reviewlens/cache/keys.py'] = @'
import hashlib
import json
from typing import Any


def build_coverage_key(parameters: dict[str, Any]) -> str:
    """Callers include source, sort, scope and adapter version; not requested limit."""
    raw = json.dumps(parameters, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
'@
$files['src/reviewlens/cache/checkpoints.py'] = @'
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from reviewlens.domain.value_objects import require_aware


@dataclass(frozen=True, slots=True)
class Checkpoint:
    state_id: UUID
    pagination_kind: str
    cursor: str | None
    newest_at: datetime | None
    oldest_at: datetime | None
    boundary_ids: tuple[str, ...]
    updated_at: datetime

    def __post_init__(self) -> None:
        for value in (self.newest_at, self.oldest_at, self.updated_at):
            require_aware(value)
        if self.newest_at and self.oldest_at and self.oldest_at > self.newest_at:
            raise ValueError("Invalid checkpoint interval")
'@
$files['src/reviewlens/storage/repositories/cache.py'] = @'
from dataclasses import asdict
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.policy import Coverage
from reviewlens.storage.models.schema import (
    collection_checkpoints, collection_items, collection_states, review_scope_members, review_scopes, reviews,
)


class SqlCollectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_scope(self, marketplace: str, external_scope_id: str, card_id: UUID) -> UUID:
        statement = insert(review_scopes).values(id=uuid4(), marketplace=marketplace,
                                                external_scope_id=external_scope_id, card_id=card_id)
        statement = statement.on_conflict_do_nothing(
            index_elements=[review_scopes.c.marketplace, review_scopes.c.external_scope_id],
        )
        await self.session.execute(statement)
        row = (await self.session.execute(select(review_scopes).where(
            review_scopes.c.marketplace == marketplace,
            review_scopes.c.external_scope_id == external_scope_id,
        ))).mappings().one()
        if row.card_id != card_id:
            raise ValueError("Review scope belongs to another Card")
        return row.id

    async def ensure_state(self, scope_id: UUID, coverage_key: str, review_sort: str) -> UUID:
        statement = insert(collection_states).values(
            id=uuid4(), scope_id=scope_id, coverage_key=coverage_key, review_sort=review_sort,
            covered_count=0, exhausted=False, complete=False,
        ).on_conflict_do_nothing(index_elements=[collection_states.c.scope_id,
                                                collection_states.c.coverage_key])
        await self.session.execute(statement)
        row = (await self.session.execute(select(collection_states).where(
            collection_states.c.scope_id == scope_id,
            collection_states.c.coverage_key == coverage_key,
        ))).mappings().one()
        if row.review_sort != review_sort:
            raise ValueError("Coverage key must include sorting")
        return row.id

    async def get(self, state_id: UUID) -> Coverage | None:
        row = (await self.session.execute(select(collection_states).where(
            collection_states.c.id == state_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Coverage(row.last_success_at, row.covered_count, row.exhausted, row.complete)

    async def save(self, state_id: UUID, coverage: Coverage, ordered_ids: tuple[UUID, ...],
                   checkpoint: Checkpoint) -> None:
        from sqlalchemy import update

        if checkpoint.state_id != state_id or coverage.covered_count != len(ordered_ids):
            raise ValueError("Checkpoint and coverage mismatch")
        if len(set(ordered_ids)) != len(ordered_ids):
            raise ValueError("Duplicate Review in coverage")
        state = (await self.session.execute(select(collection_states).where(
            collection_states.c.id == state_id,
        ).with_for_update())).mappings().one()
        scope = (await self.session.execute(select(review_scopes).where(
            review_scopes.c.id == state.scope_id,
        ))).mappings().one()
        if ordered_ids:
            found = (await self.session.execute(select(reviews.c.id).where(
                reviews.c.id.in_(ordered_ids), reviews.c.card_id == scope.card_id,
                reviews.c.marketplace == scope.marketplace,
            ))).scalars().all()
            if set(found) != set(ordered_ids):
                raise ValueError("Coverage contains a Review from another Card or source")
        # Replace coverage positions only; Review and revision history remain untouched.
        await self.session.execute(delete(collection_items).where(collection_items.c.state_id == state_id))
        if ordered_ids:
            await self.session.execute(insert(collection_items), [
                {"state_id": state_id, "position": i, "review_id": key}
                for i, key in enumerate(ordered_ids)
            ])
            await self.session.execute(insert(review_scope_members).on_conflict_do_nothing(), [
                {"scope_id": scope.id, "review_id": key, "marketplace": scope.marketplace}
                for key in ordered_ids
            ])
        await self.session.execute(update(collection_states).where(
            collection_states.c.id == state_id,
        ).values(**asdict(coverage)))
        values = asdict(checkpoint)
        values["boundary_ids"] = list(checkpoint.boundary_ids)
        statement = insert(collection_checkpoints).values(**values)
        await self.session.execute(statement.on_conflict_do_update(
            index_elements=[collection_checkpoints.c.state_id],
            set_={key: value for key, value in values.items() if key != "state_id"},
        ))

    async def checkpoint(self, state_id: UUID) -> Checkpoint | None:
        row = (await self.session.execute(select(collection_checkpoints).where(
            collection_checkpoints.c.state_id == state_id,
        ))).mappings().one_or_none()
        if row is None:
            return None
        return Checkpoint(row.state_id, row.pagination_kind, row.cursor, row.newest_at,
                          row.oldest_at, tuple(row.boundary_ids), row.updated_at)
'@
$files['src/reviewlens/storage/locks.py'] = @'
import hashlib

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_scope(session: AsyncSession, scope_key: str) -> None:
    """Transaction-scoped lock; never hold this transaction during HTTP operations."""
    lock_id = int.from_bytes(hashlib.sha256(scope_key.encode()).digest()[:8], "big", signed=True)
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
'@
$files['src/reviewlens/storage/unit_of_work.py'] = @'
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reviewlens.storage.repositories.cache import SqlCollectionRepository
from reviewlens.storage.repositories.catalog import SqlCardRepository, SqlVariantRepository
from reviewlens.storage.repositories.discovery import SqlDiscoveryRepository
from reviewlens.storage.repositories.reviews import SqlReviewRepository


class SqlUnitOfWork:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.session: AsyncSession
        self.cards: SqlCardRepository
        self.variants: SqlVariantRepository
        self.reviews: SqlReviewRepository
        self.collection: SqlCollectionRepository
        self.discovery: SqlDiscoveryRepository

    async def __aenter__(self) -> "SqlUnitOfWork":
        self.session = self.factory()
        self.cards = SqlCardRepository(self.session)
        self.variants = SqlVariantRepository(self.session)
        self.reviews = SqlReviewRepository(self.session)
        self.collection = SqlCollectionRepository(self.session)
        self.discovery = SqlDiscoveryRepository(self.session)
        return self

    async def commit(self) -> None:
        await self.session.commit()

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            await self.session.rollback()
        finally:
            await self.session.close()
'@
$files['src/reviewlens/storage/smoke.py'] = @'
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select, text

from reviewlens.cache.checkpoints import Checkpoint
from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import Coverage
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import Review, ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import CardIdentity, ReviewIdentity, utc_now
from reviewlens.storage.database import Target, create_database_engine
from reviewlens.storage.locks import lock_scope
from reviewlens.storage.models.schema import cards, collection_checkpoints, reviews, review_revisions
from reviewlens.storage.repositories.discovery import DiscoveryEntry
from reviewlens.storage.session import session_factory
from reviewlens.storage.unit_of_work import SqlUnitOfWork


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


async def smoke_database(root: Path, target: Target = "main") -> None:
    engine = create_database_engine(root, target=target)
    factory = session_factory(engine)
    key = f"smoke-{uuid4()}"
    identity = CardIdentity(Marketplace.WB, key)
    try:
        async with SqlUnitOfWork(factory) as uow:
            session = uow.session
            role = (await session.execute(text("""
                SELECT current_database() AS db, rolsuper AS superuser,
                    has_schema_privilege(current_user, 'public', 'CREATE') AS can_create
                FROM pg_roles WHERE rolname = current_user
            """))).mappings().one()
            require(not role.superuser and not role.can_create, "Application role has excessive privileges")
            if target == "test":
                require(role.db.endswith("_test"), "Refusing tests outside test database")
            version = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            require(version == "0002_collection_cache", "Unexpected database migration revision")
            similarity = (await session.execute(text(
                "SELECT CAST(:a AS vector) <=> CAST(:b AS vector)"
            ), {"a": "[1,0,0]", "b": "[1,0,0]"})).scalar_one()
            require(abs(float(similarity)) < 1e-8, "Vector test failed")
            await lock_scope(session, key)
            card = await uow.cards.upsert(Card(identity, "Synthetic smoke Card", ""))
            duplicate = await uow.cards.upsert(Card(identity, card.title, card.canonical_url))
            require(card.id == duplicate.id, "Card upsert duplicated identity")
            require(await uow.cards.get(identity) == card, "Card read mismatch")
            variant = Variant(Marketplace.WB, key, card.id, "Synthetic Variant")
            saved, = await uow.variants.upsert_many((variant,))
            repeated, = await uow.variants.upsert_many((replace(variant, id=uuid4()),))
            require(saved.id == repeated.id, "Variant upsert duplicated identity")
            review = Review(ReviewIdentity(Marketplace.WB, key), card.id, variant_id=saved.id)
            revision = ReviewRevision(review.id, 1, card.id, "smoke-hash", "smoke",
                                      variant_id_at_collection=saved.id, rating=5)
            require((await uow.reviews.upsert_many(((review, revision),))).inserted == 1,
                    "Review insert failed")
            require((await uow.reviews.upsert_many(((review, revision),))).unchanged == 1,
                    "Review upsert duplicated identity or revision")
            changed = replace(revision, rating=4, content_hash="smoke-hash-2")
            require((await uow.reviews.upsert_many(((review, changed),))).updated == 1,
                    "Review update failed")
            review_id = (await session.execute(select(reviews.c.id).where(
                reviews.c.external_review_id == key, reviews.c.marketplace == Marketplace.WB,
            ))).scalar_one()
            count = (await session.execute(select(func.count()).select_from(review_revisions).where(
                review_revisions.c.review_id == review_id,
            ))).scalar_one()
            require(count == 2, "Review revision history mismatch")
            discovery = DiscoveryEntry(key, "wb", "query", "smoke", "relevance", "smoke",
                                       utc_now(), True, (card.id,))
            await uow.discovery.save(discovery)
            require(await uow.discovery.get(key) == discovery, "Discovery cache read failed")
            scope = await uow.collection.ensure_scope("wb", key, card.id)
            coverage_key = build_coverage_key({"scope": key, "sort": "newest", "version": "smoke"})
            state = await uow.collection.ensure_state(scope, coverage_key, "newest")
            now = utc_now()
            coverage = Coverage(now, 1, True, True)
            checkpoint = Checkpoint(state, "cursor", None, now, now, (key,), now)
            await uow.collection.save(state, coverage, (review_id,), checkpoint)
            require(await uow.collection.get(state) == coverage, "Coverage read failed")
            require(await uow.collection.checkpoint(state) == checkpoint, "Checkpoint read failed")
            # Exercise deferred foreign keys before rollback. No permanent records are committed.
            await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        async with factory() as session:
            card_count = (await session.execute(select(func.count()).select_from(cards).where(
                cards.c.external_card_id == key,
            ))).scalar_one()
            review_count = (await session.execute(select(func.count()).select_from(reviews).where(
                reviews.c.external_review_id == key,
            ))).scalar_one()
            checkpoint_count = (await session.execute(select(func.count()).select_from(
                collection_checkpoints,
            ).where(collection_checkpoints.c.state_id == state))).scalar_one()
            require(card_count == review_count == checkpoint_count == 0, "Rollback verification failed")
    finally:
        await engine.dispose()
'@
$files['src/reviewlens/cli/database.py'] = @'
import asyncio
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from reviewlens.config.loader import load_secrets, load_settings
from reviewlens.domain.exceptions import ConfigurationError

app = typer.Typer(no_args_is_help=True)


@app.command()
def preflight(root: Annotated[Path, typer.Option("--root")] = Path("."),
              test: Annotated[bool, typer.Option("--test")] = False) -> None:
    """Validate database configuration and credentials without connecting."""
    try:
        load_settings(root)
        secrets = load_secrets(root)
        selected = ((secrets.test_db_password, secrets.test_db_migration_password,
                     secrets.test_db_admin_password) if test else
                    (secrets.db_password, secrets.db_migration_password, secrets.db_admin_password))
        values = [item.get_secret_value() for item in selected if item is not None]
        if len(values) != 3 or any(not value.strip() for value in values) or len(set(values)) != 3:
            raise ConfigurationError("Set three distinct non-empty passwords in .env")
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except (ValidationError, OSError):
        typer.echo("CONFIG ERROR: database credentials could not be read", err=True)
        raise typer.Exit(2) from None
    typer.echo("DB CONFIG OK")


@app.command()
def smoke(root: Annotated[Path, typer.Option("--root")] = Path("."),
          test: Annotated[bool, typer.Option("--test")] = False) -> None:
    """Verify PostgreSQL, pgvector, upserts, revisions and rollback."""
    from sqlalchemy.exc import OperationalError, SQLAlchemyError

    from reviewlens.storage.smoke import smoke_database

    try:
        asyncio.run(smoke_database(root, "test" if test else "main"))
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except OperationalError:
        typer.echo("DB ERROR: connection failed; check Docker, credentials and port", err=True)
        raise typer.Exit(3) from None
    except (SQLAlchemyError, RuntimeError, ValueError):
        typer.echo("DB ERROR: smoke failed; verify migrations, role grants and schema", err=True)
        raise typer.Exit(1) from None
    typer.echo("POSTGRES OK")
    typer.echo("PGVECTOR OK")
    typer.echo("UPSERT AND REVISIONS OK")
    typer.echo("CACHE CHECKPOINT OK")
    typer.echo("ROLLBACK OK")
    typer.echo("DB SMOKE OK")
'@
$files['src/reviewlens/cli/app.py'] = @'
from pathlib import Path
from typing import Annotated

import typer

from reviewlens.cli.database import app as database_app
from reviewlens.cli.doctor import run_doctor
from reviewlens.domain.exceptions import ConfigurationError

app = typer.Typer(no_args_is_help=True, add_completion=False)
app.add_typer(database_app, name="db")


@app.callback()
def main() -> None:
    """ReviewLens command-line interface."""


@app.command()
def doctor(root: Annotated[Path, typer.Option("--root", help="Project directory")] = Path(".")) -> None:
    """Check configuration and core without database or network access."""
    try:
        run_doctor(root)
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except (RuntimeError, OSError):
        typer.echo("CORE ERROR: local diagnostic failed", err=True)
        raise typer.Exit(1) from None
'@
$files['tests/unit/test_storage_config.py'] = @'
from pathlib import Path

import pytest

from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.storage.database import database_url


def test_database_urls(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "fake:@/#%")
    monkeypatch.setenv("REVIEWLENS_TEST_DB_MIGRATION_PASSWORD", "test-placeholder")
    main = database_url(config_root)
    test = database_url(config_root, target="test", migration=True)
    assert main.password == "fake:@/#%"
    assert "fake:" not in str(main)
    assert main.username == "reviewlens_app"
    assert test.database == "reviewlens_test" and test.port != main.port
    assert test.username == "reviewlens_test_migrate"


def test_missing_password(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "")
    with pytest.raises(ConfigurationError):
        database_url(config_root)
'@
$files['tests/unit/test_cache_policy.py'] = @'
from datetime import timedelta

from reviewlens.cache.keys import build_coverage_key
from reviewlens.cache.policy import CacheDecision, CachePolicy, Coverage
from reviewlens.domain.enums import CacheMode
from reviewlens.domain.value_objects import utc_now


def test_cache_coverage_and_ttl() -> None:
    now = utc_now()
    ttl = timedelta(hours=24)
    fresh = Coverage(now, 50, False, True)
    old = Coverage(now - ttl, 50, False, True)
    exhausted = Coverage(now, 1, True, True)
    partial = Coverage(now, 50, False, False)
    cases = [
        (CacheMode.AUTO, fresh, 50, CacheDecision.HIT),
        (CacheMode.AUTO, fresh, 51, CacheDecision.EXTEND),
        (CacheMode.AUTO, old, 20, CacheDecision.REFRESH),
        (CacheMode.AUTO, exhausted, 50, CacheDecision.HIT),
        (CacheMode.AUTO, partial, 20, CacheDecision.EXTEND),
        (CacheMode.AUTO, None, 20, CacheDecision.MISS),
        (CacheMode.REFRESH, fresh, 20, CacheDecision.REFRESH),
        (CacheMode.OFFLINE, old, 20, CacheDecision.STALE),
        (CacheMode.OFFLINE, partial, 20, CacheDecision.OFFLINE_MISS),
    ]
    for mode, state, limit, expected in cases:
        assert CachePolicy.evaluate(mode, state, limit=limit, ttl=ttl, now=now) == expected


def test_cache_key_sort_separation() -> None:
    assert build_coverage_key({"scope": "1", "sort": "newest"}) == build_coverage_key(
        {"sort": "newest", "scope": "1"},
    )
    assert build_coverage_key({"scope": "1", "sort": "newest"}) != build_coverage_key(
        {"scope": "1", "sort": "oldest"},
    )
'@
$files['tests/integration/test_postgres.py'] = @'
import os
from pathlib import Path

import pytest

from reviewlens.storage.smoke import smoke_database


@pytest.mark.skipif(os.environ.get("REVIEWLENS_RUN_DB_TESTS") != "1",
                    reason="Explicit isolated database test opt-in required")
@pytest.mark.asyncio
async def test_postgres_upserts_cache_and_rollback() -> None:
    await smoke_database(Path(__file__).resolve().parents[2], "test")
'@
$files['scripts/smoke_test_stage2.ps1'] = @'
# Requires explicit database initialization and migration by the developer.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $Root '.venv/Scripts/python.exe'
Push-Location -LiteralPath $Root
try {
    & $python -m reviewlens doctor
    if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
    & $python -m reviewlens db smoke
    if ($LASTEXITCODE -ne 0) { throw 'Database smoke failed.' }
    Write-Host 'STAGE 2 OK' -ForegroundColor Green
} finally { Pop-Location }
'@
$files['.env'] = @'
# Copy to .env and fill separate strong passwords before starting PostgreSQL.
REVIEWLENS_DB_PASSWORD=
REVIEWLENS_DB_MIGRATION_PASSWORD=
REVIEWLENS_DB_ADMIN_PASSWORD=
REVIEWLENS_TEST_DB_PASSWORD=
REVIEWLENS_TEST_DB_MIGRATION_PASSWORD=
REVIEWLENS_TEST_DB_ADMIN_PASSWORD=
REVIEWLENS_WB_API_TOKEN=
REVIEWLENS_OZON_API_TOKEN=
REVIEWLENS_OZON_CLIENT_ID=
REVIEWLENS_AUTHOR_HMAC_SECRET=
# Example non-secret override:
# REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS=10
'@
$files['src/reviewlens/storage/repositories/discovery.py'] = @'
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from reviewlens.domain.value_objects import require_aware
from reviewlens.storage.models.schema import cards, discovery_cache, discovery_cache_items


@dataclass(frozen=True, slots=True)
class DiscoveryEntry:
    cache_key: str
    marketplace: str
    input_type: str
    input_value: str
    card_sort: str
    adapter_version: str
    fetched_at: datetime
    exhausted: bool
    card_ids: tuple[UUID, ...]


class SqlDiscoveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, cache_key: str) -> DiscoveryEntry | None:
        row = (await self.session.execute(select(discovery_cache).where(
            discovery_cache.c.cache_key == cache_key,
        ).with_for_update(read=True))).mappings().one_or_none()
        if row is None:
            return None
        ids = (await self.session.execute(select(discovery_cache_items.c.card_id).where(
            discovery_cache_items.c.cache_id == row.id,
        ).order_by(discovery_cache_items.c.position))).scalars().all()
        return DiscoveryEntry(row.cache_key, row.marketplace, row.input_type, row.input_value,
                              row.card_sort, row.adapter_version, row.fetched_at,
                              row.exhausted, tuple(ids))

    async def save(self, entry: DiscoveryEntry) -> None:
        require_aware(entry.fetched_at)
        if len(set(entry.card_ids)) != len(entry.card_ids):
            raise ValueError("Duplicate Card in discovery cache")
        if entry.card_ids:
            found = (await self.session.execute(select(cards.c.id).where(
                cards.c.id.in_(entry.card_ids), cards.c.marketplace == entry.marketplace,
            ))).scalars().all()
            if set(found) != set(entry.card_ids):
                raise ValueError("Discovery cache contains a Card from another marketplace")
        values = {"cache_key": entry.cache_key, "marketplace": entry.marketplace,
                  "input_type": entry.input_type, "input_value": entry.input_value,
                  "card_sort": entry.card_sort, "adapter_version": entry.adapter_version,
                  "fetched_at": entry.fetched_at, "exhausted": entry.exhausted}
        statement = insert(discovery_cache).values(id=uuid4(), **values)
        statement = statement.on_conflict_do_update(
            index_elements=[discovery_cache.c.cache_key],
            set_={"fetched_at": entry.fetched_at, "exhausted": entry.exhausted},
            where=(discovery_cache.c.fetched_at <= entry.fetched_at),
        ).returning(discovery_cache.c.id)
        cache_id = (await self.session.execute(statement)).scalar_one_or_none()
        if cache_id is None:
            return  # A newer successful collection is already stored.
        await self.session.execute(delete(discovery_cache_items).where(
            discovery_cache_items.c.cache_id == cache_id,
        ))
        if entry.card_ids:
            await self.session.execute(insert(discovery_cache_items), [
                {"cache_id": cache_id, "position": pos, "card_id": card_id}
                for pos, card_id in enumerate(entry.card_ids)
            ])
'@
$files['.github/workflows/stage2.yml'] = @'
name: Stage 2 PostgreSQL checks
on: [push, pull_request]
jobs:
  postgres:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --locked --group dev
      - shell: bash
        run: |
          find config -name '*.yaml.example' -exec sh -c 'cp "$1" "${1%.example}"' _ {} \;
          cp compose.yaml.example compose.yaml
          cp alembic.ini.example alembic.ini
          uv run --no-sync python -c 'import secrets; from pathlib import Path; Path(".env").write_text("".join(f"REVIEWLENS_TEST_DB_{name}={secrets.token_hex(32)}\n" for name in ("PASSWORD", "MIGRATION_PASSWORD", "ADMIN_PASSWORD")))'
          uv run --no-sync python -m reviewlens db preflight --test
          docker compose --profile test up -d --wait postgres-test
          uv run --no-sync alembic -x target=test upgrade head
          REVIEWLENS_RUN_DB_TESTS=1 uv run --no-sync python -m pytest tests/integration -q
      - if: always()
        run: docker compose --profile test down
'@

$expected = @{}
$expected['src/reviewlens/config/schemas.py'] = @('e137dfcbc592bd89bce6de227e6f19d31077d0018c714ad1fb1e24d1aeb9db4e', '5ea51a3a3a06e25431c899e26eca32249f26a757d01ee5f7fbd3eb90ecce1f00')
$expected['config/database.yaml.example'] = '909ba57402660dbd2be214e1f54dc4627cbdde8c79ea0ce7ec60e9e6d3844772'
$expected['config/database.yaml'] = '909ba57402660dbd2be214e1f54dc4627cbdde8c79ea0ce7ec60e9e6d3844772'
$expected['.env.example'] = 'd5b6659013b03de7436781d4543b1e7181dddbf82149f15b0c0326ab72433b2c'
$expected['src/reviewlens/cli/app.py'] = @('100a6d5a3c375354fcc59f4cf1003cae53985ed717e2f7191b28fa31300c5759', '6307ecdf8747ce6af02eb08a7506386b86e95f15dc0cc84780c7d53f55df6ebb', '8b474abca63c3441be2e0714031a5d9122b9ec2fd688fe8cfa280d3be5d0866f', '910bd21c0e955446461b36dbb72e265f552fb88aa0eeb9295145493756aace20', 'c5645e1887790df90914887a3a8e853a6058ecb7c76355b73aa88b4cc995bb7c', 'c7b38d0141adc4f8d7a8d5b38cb02b8b259929e7fa2d956eb93b855d1e47b641', 'cd983798693a272a7ce4233763da0932878c6726eb24d2fcb5eee44e67a17d10')

function Normalize-Text([string]$Text) {
    return (($Text -replace "`r`n", "`n") -replace "`r", "`n").TrimEnd("`n") + "`n"
}
function Get-TextHash([string]$Text) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([BitConverter]::ToString($sha.ComputeHash($utf8.GetBytes((Normalize-Text $Text))))).Replace('-', '').ToLowerInvariant()
    }
    finally { $sha.Dispose() }
}
function Assert-SafePath([string]$Relative) {
    $cursor = $Root
    $rootItem = Get-Item -LiteralPath $Root -Force
    if (($rootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw 'Project root is a reparse point. Use the actual directory.'
    }
    foreach ($segment in ($Relative -split '/')) {
        $cursor = Join-Path $cursor $segment
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Refusing to write through a link: $cursor"
            }
        }
    }
}
# Stage 1 is required. Do not silently treat an unimplemented scaffold as stage 1.
foreach ($required in @('src/reviewlens/config/schemas.py', 'src/reviewlens/cli/app.py', 'config/database.yaml.example')) {
    Assert-SafePath $required
    $path = Join-Path $Root $required
    if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or
        [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($path))) {
        throw "Stage 1 incomplete: $required"
    }
}
# Ensure the generated local configuration and credentials will remain outside Git.
$ignore = [System.IO.File]::ReadAllText((Join-Path $Root '.gitignore'))
foreach ($pattern in @('.env', 'var/', '.venv/', 'config/**/*.yaml', 'compose.yaml', 'alembic.ini')) {
    if (($ignore -split '\r?\n') -notcontains $pattern) {
        throw "Missing required .gitignore rule: $pattern"
    }
}
# Normalize generated import blocks in a temporary workspace, never user files.
if (-not $SkipChecks) {
    $temp = Join-Path ([System.IO.Path]::GetTempPath()) ('reviewlens-stage2-' + [guid]::NewGuid().ToString('N'))
    [void][System.IO.Directory]::CreateDirectory($temp)
    Push-Location -LiteralPath $Root
    try {
        $helperPath = Join-Path $temp 'prepare_imports.py'
        $helperCode = @'
import pathlib
import subprocess
import sys

src, dst, name = sys.argv[1:]
result = subprocess.run(
    [sys.executable, "-m", "ruff", "check", "--select", "I001", "--fix",
     "--stdin-filename", name, "-"],
    input=pathlib.Path(src).read_bytes(),
    stdout=subprocess.PIPE,
    check=True,
)
pathlib.Path(dst).write_bytes(result.stdout)
'@
        [System.IO.File]::WriteAllText($helperPath, $helperCode, $utf8)
        foreach ($relative in @($files.Keys)) {
            if ($relative -notlike '*.py') { continue }
            $inputPath = Join-Path $temp 'input.py'
            $outputPath = Join-Path $temp 'output.py'
            [System.IO.File]::WriteAllText($inputPath, (Normalize-Text $files[$relative]), $utf8)
            & $python $helperPath $inputPath $outputPath (Join-Path $Root $relative)
            if ($LASTEXITCODE -ne 0) { throw "Ruff import preparation failed: $relative" }
            $files[$relative] = [System.IO.File]::ReadAllText($outputPath)
        }
    }
    finally {
        Pop-Location
        Remove-Item -LiteralPath $temp -Recurse -Force
    }
}
$plan = [ordered]@{}
$before = @{}
$conflicts = @()
$backupCli = $false
foreach ($relative in $files.Keys) {
    Assert-SafePath $relative
    $path = Join-Path $Root $relative
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Not a file: $path" }
        # Never read or replace an existing .env, even if empty.
        if ($relative -eq '.env') {
            Write-Host 'PRESERVED .env (add missing stage 2 keys manually)'
            continue
        }
        $existing = [System.IO.File]::ReadAllText($path)
        if ((Normalize-Text $existing) -ceq (Normalize-Text $files[$relative])) {
            Write-Host "UNCHANGED $relative"
            continue
        }
        $hash = Get-TextHash $existing
        if (-not [string]::IsNullOrWhiteSpace($existing)) {
            if (-not $expected.ContainsKey($relative) -or $expected[$relative] -cnotcontains $hash) {
                if ($relative -eq 'src/reviewlens/cli/app.py' -and $AcceptCliReplacement) {
                    $backupCli = $true
                    Write-Host 'Explicit CLI replacement requested; original will be backed up.' -ForegroundColor Yellow
                }
                else {
                    $conflicts += $relative
                    continue
                }
            }
        }
        $before[$relative] = $hash
    }
    else {
        $before[$relative] = $null
    }
    $plan[$relative] = Normalize-Text $files[$relative]
}
if ($conflicts.Count -gt 0) {
    $conflicts | ForEach-Object { Write-Host "CONFLICT $_" -ForegroundColor Yellow }
    throw 'Modified files detected. No project files were written. Keep your changes and merge stage 2 manually.'
}
# Recheck each destination under an exclusive handle. Do not overwrite a file edited during installation.
foreach ($relative in $plan.Keys) {
    Assert-SafePath $relative
    $path = Join-Path $Root $relative
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($path))
    $mode = [System.IO.FileMode]::Open
    if ($null -eq $before[$relative]) { $mode = [System.IO.FileMode]::CreateNew }
    $stream = [System.IO.File]::Open($path, $mode, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    try {
        if ($mode -eq [System.IO.FileMode]::Open) {
            $reader = [System.IO.StreamReader]::new($stream, $utf8, $true, 1024, $true)
            try { $current = $reader.ReadToEnd() } finally { $reader.Dispose() }
            if ((Get-TextHash $current) -cne $before[$relative]) {
                throw "File changed during installation: $relative"
            }
        }
        if ($backupCli -and $relative -eq 'src/reviewlens/cli/app.py') {
            $backupRelative = 'var/backups/stage2-cli-' + [guid]::NewGuid().ToString('N') + '.py.bak'
            Assert-SafePath $backupRelative
            $backupPath = Join-Path $Root $backupRelative
            [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($backupPath))
            $stream.Position = 0
            $backupStream = [System.IO.File]::Open($backupPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
            try { $stream.CopyTo($backupStream) } finally { $backupStream.Dispose() }
            Write-Host "BACKUP $backupPath"
        }
        $bytes = $utf8.GetBytes($plan[$relative])
        $stream.Position = 0
        $stream.SetLength(0)
        $stream.Write($bytes, 0, $bytes.Length)
    }
    finally { $stream.Dispose() }
    Write-Host "WRITTEN $relative"
}
Write-Host "STAGE 2 FILES READY: $Root ($($plan.Count) written)" -ForegroundColor Green
Write-Host 'No Docker containers were started and no migrations were executed.'
if ($SkipChecks) {
    Write-Host 'Local checks skipped. Stage 2 is not verified.' -ForegroundColor Yellow
    return
}
Push-Location -LiteralPath $Root
try {
    & $python -m reviewlens doctor
    if ($LASTEXITCODE -ne 0) { throw 'Doctor failed. Files remain for inspection.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed. Files remain for inspection.' }
    & $python -m ruff check src tests
    if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed. Files remain for inspection.' }
    Write-Host 'STAGE 2 LOCAL CHECKS OK' -ForegroundColor Green
    Write-Host 'Database verification pending: configure .env, run db preflight, start Docker, explicitly apply migrations, run db smoke.'
}
finally { Pop-Location }
