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
