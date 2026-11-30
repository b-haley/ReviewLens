# ReviewLens stage 1: configuration, domain, bootstrap, doctor, logging and tests.
# PowerShell 5.1 / 7. Run from the project root or pass -Root.
# No network, database operations, dependency installation or deletion of project data.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath (Join-Path $Root 'src/reviewlens/__init__.py') -PathType Leaf)) {
    throw 'Project scaffold not found. Run init_project.ps1 first or pass -Root.'
}
if (-not (Test-Path -LiteralPath (Join-Path $Root '.gitignore') -PathType Leaf)) {
    throw 'Missing .gitignore. Initialize the project first.'
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing. Run install_dependencies.ps1 first (or use -SkipChecks).'
}
$files = [ordered]@{}
$files['src/reviewlens/__init__.py'] = @'
"""ReviewLens application package."""
'@
$files['src/reviewlens/domain/exceptions.py'] = @'
class DomainError(ValueError):
    """A domain invariant was violated."""


class ConfigurationError(ValueError):
    """Configuration is missing or invalid."""
'@
$files['src/reviewlens/domain/enums.py'] = @'
from enum import StrEnum


class Marketplace(StrEnum):
    WB = "wb"
    OZON = "ozon"


class InputType(StrEnum):
    QUERY = "query"
    PRODUCT_URL = "product_url"
    CATEGORY_URL = "category_url"


class CardSort(StrEnum):
    RELEVANCE = "relevance"
    POPULARITY = "popularity"
    RATING = "rating"
    REVIEW_COUNT = "review_count"


class ReviewSort(StrEnum):
    NEWEST = "newest"
    OLDEST = "oldest"
    MOST_HELPFUL = "most_helpful"
    HIGHEST_RATING = "highest_rating"
    LOWEST_RATING = "lowest_rating"


class AnalysisProfile(StrEnum):
    FAST = "fast"
    STANDARD = "standard"
    DEEP = "deep"


class CacheMode(StrEnum):
    AUTO = "auto"
    REFRESH = "refresh"
    OFFLINE = "offline"
    REANALYZE = "reanalyze"


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class IdentityKind(StrEnum):
    NATIVE = "native"
    DERIVED = "derived"
    PROVISIONAL = "provisional"


class IdentityQuality(StrEnum):
    NATIVE = "native"
    DERIVED = "derived"
    AMBIGUOUS = "ambiguous"


class GroupingStatus(StrEnum):
    CONFIRMED = "confirmed"
    INFERRED = "inferred"
    AMBIGUOUS = "ambiguous"
'@
$files['src/reviewlens/domain/value_objects.py'] = @'
from dataclasses import dataclass
from datetime import UTC, datetime

from reviewlens.domain.enums import Marketplace
from reviewlens.domain.exceptions import DomainError


def utc_now() -> datetime:
    return datetime.now(UTC)


def require_aware(value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise DomainError("Timestamp must be timezone-aware")


@dataclass(frozen=True, slots=True)
class CardIdentity:
    marketplace: Marketplace
    external_card_id: str

    def __post_init__(self) -> None:
        if not self.external_card_id.strip():
            raise DomainError("Card identity cannot be empty")


@dataclass(frozen=True, slots=True)
class ReviewIdentity:
    marketplace: Marketplace
    external_review_id: str

    def __post_init__(self) -> None:
        if not self.external_review_id.strip():
            raise DomainError("Review identity cannot be empty")


@dataclass(frozen=True, slots=True)
class JobLimits:
    max_cards: int
    max_reviews: int
'@
$files['src/reviewlens/domain/entities/card.py'] = @'
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import IdentityKind
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import CardIdentity, utc_now


@dataclass(frozen=True, slots=True)
class Card:
    identity: CardIdentity
    title: str
    canonical_url: str
    identity_kind: IdentityKind = IdentityKind.NATIVE
    id: UUID = field(default_factory=uuid4)
    brand: str | None = None
    category_external_id: str | None = None
    seller_external_id: str | None = None
    source_rating: float | None = None
    source_review_count: int | None = None
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.source_rating is not None and not 0 <= self.source_rating <= 5:
            raise DomainError("Card rating must be between 0 and 5")
        if self.source_review_count is not None and self.source_review_count < 0:
            raise DomainError("Review count cannot be negative")
'@
$files['src/reviewlens/domain/entities/variant.py'] = @'
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from reviewlens.domain.enums import Marketplace
from reviewlens.domain.exceptions import DomainError


@dataclass(frozen=True, slots=True)
class Variant:
    marketplace: Marketplace
    external_variant_id: str
    card_id: UUID
    title: str
    id: UUID = field(default_factory=uuid4)
    external_product_id: str | None = None
    brand: str | None = None
    model_name: str | None = None
    manufacturer_code: str | None = None
    color: str | None = None
    size: str | None = None

    def __post_init__(self) -> None:
        if not self.external_variant_id.strip():
            raise DomainError("Variant identity cannot be empty")
'@
$files['src/reviewlens/domain/entities/product_group.py'] = @'
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import GroupingStatus
from reviewlens.domain.exceptions import DomainError


@dataclass(frozen=True, slots=True)
class ProductGroup:
    card_id: UUID
    grouping_revision_id: UUID
    group_key: str
    variant_ids: tuple[UUID, ...]
    grouping_status: GroupingStatus
    grouping_confidence: float
    id: UUID = field(default_factory=uuid4)
    display_name: str = ""

    def __post_init__(self) -> None:
        if not self.group_key.strip() or not self.variant_ids:
            raise DomainError("ProductGroup requires a key and variants")
        if len(set(self.variant_ids)) != len(self.variant_ids):
            raise DomainError("Duplicate variants in ProductGroup")
        if not 0 <= self.grouping_confidence <= 1:
            raise DomainError("Invalid grouping confidence")

    def validate_membership(self, card: Card, variants: tuple[Variant, ...]) -> None:
        if card.id != self.card_id or set(self.variant_ids) != {v.id for v in variants}:
            raise DomainError("ProductGroup membership mismatch")
        if any(v.card_id != card.id or v.marketplace != card.identity.marketplace for v in variants):
            raise DomainError("Variants must belong to the same Card and marketplace")
'@
$files['src/reviewlens/domain/entities/review.py'] = @'
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import IdentityQuality
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import ReviewIdentity, require_aware, utc_now


@dataclass(frozen=True, slots=True)
class Review:
    identity: ReviewIdentity
    card_id: UUID
    id: UUID = field(default_factory=uuid4)
    variant_id: UUID | None = None
    current_revision_id: UUID | None = None
    identity_quality: IdentityQuality = IdentityQuality.NATIVE
    first_seen_at: datetime = field(default_factory=utc_now)
    source_deleted: bool = False


@dataclass(frozen=True, slots=True)
class ReviewRevision:
    review_id: UUID
    revision_number: int
    card_id_at_collection: UUID
    content_hash: str
    normalization_version: str
    id: UUID = field(default_factory=uuid4)
    variant_id_at_collection: UUID | None = None
    rating: int | None = None
    text_original: str | None = None
    text_normalized: str | None = None
    text_lexical: str | None = None
    text_hash: str | None = None
    author_key: str | None = None
    published_at: datetime | None = None
    source_updated_at: datetime | None = None
    has_photo: bool | None = None
    photo_count: int | None = None
    has_video: bool | None = None
    video_count: int | None = None
    verified_purchase: bool | None = None
    collected_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.revision_number < 1 or not self.content_hash or not self.normalization_version:
            raise DomainError("Invalid Review revision")
        if self.rating is not None and not 1 <= self.rating <= 5:
            raise DomainError("Review rating must be between 1 and 5")
        if any(n is not None and n < 0 for n in (self.photo_count, self.video_count)):
            raise DomainError("Media count cannot be negative")
        for value in (self.published_at, self.source_updated_at, self.collected_at):
            require_aware(value)
'@
$files['src/reviewlens/domain/entities/job.py'] = @'
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import AnalysisProfile, CacheMode, CardSort, InputType, Marketplace, ReviewSort
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import JobLimits, utc_now


@dataclass(frozen=True, slots=True)
class JobSpec:
    marketplaces: tuple[Marketplace, ...]
    input_type: InputType
    input_value: str
    card_limit: int
    review_limit: int
    min_reviews: int
    card_sort: CardSort
    review_sort: ReviewSort
    analysis_profile: AnalysisProfile
    cache_mode: CacheMode

    def validate(self, limits: JobLimits) -> None:
        if not self.marketplaces or len(set(self.marketplaces)) != len(self.marketplaces):
            raise DomainError("Select distinct marketplaces")
        if not self.input_value.strip():
            raise DomainError("Input cannot be empty")
        if self.input_type != InputType.QUERY and len(self.marketplaces) != 1:
            raise DomainError("A URL requires exactly one marketplace")
        if not 1 <= self.card_limit <= limits.max_cards:
            raise DomainError("Invalid card_limit")
        if not 1 <= self.min_reviews <= self.review_limit <= limits.max_reviews:
            raise DomainError("Invalid review limits")


@dataclass(frozen=True, slots=True)
class Job:
    spec: JobSpec
    settings_snapshot: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
'@
$files['src/reviewlens/domain/entities/run.py'] = @'
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import RunStatus
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now


_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.PENDING: frozenset({RunStatus.RUNNING, RunStatus.CANCELLED}),
    RunStatus.RUNNING: frozenset({RunStatus.COMPLETED, RunStatus.PARTIAL, RunStatus.FAILED,
                                 RunStatus.CANCELLING, RunStatus.INTERRUPTED}),
    RunStatus.CANCELLING: frozenset({RunStatus.CANCELLED, RunStatus.INTERRUPTED}),
}
_TERMINAL = frozenset(RunStatus) - frozenset(_TRANSITIONS)


@dataclass(frozen=True, slots=True)
class Run:
    job_id: UUID
    attempt_number: int
    algorithm_version: str
    effective_config_hash: str
    id: UUID = field(default_factory=uuid4)
    status: RunStatus = RunStatus.PENDING
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.attempt_number < 1 or not self.algorithm_version or not self.effective_config_hash:
            raise DomainError("Invalid Run metadata")

    def transition(self, status: RunStatus) -> "Run":
        if status not in _TRANSITIONS.get(self.status, frozenset()):
            raise DomainError(f"Invalid Run transition: {self.status} -> {status}")
        now = utc_now()
        return replace(self, status=status,
                       started_at=now if status == RunStatus.RUNNING else self.started_at,
                       finished_at=now if status in _TERMINAL else self.finished_at)
'@
$files['src/reviewlens/domain/entities/snapshot.py'] = @'
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import ReviewSort
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now


@dataclass(frozen=True, slots=True)
class Snapshot:
    card_id: UUID
    grouping_revision_id: UUID
    review_revision_ids: tuple[UUID, ...]
    review_sort: ReviewSort
    snapshot_hash: str
    id: UUID = field(default_factory=uuid4)
    product_group_id: UUID | None = None
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if len(set(self.review_revision_ids)) != len(self.review_revision_ids):
            raise DomainError("Duplicate Review revision in Snapshot")
        if not self.snapshot_hash:
            raise DomainError("Snapshot hash cannot be empty")

    @property
    def review_count(self) -> int:
        return len(self.review_revision_ids)
'@
$files['src/reviewlens/domain/entities/analysis_result.py'] = @'
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from reviewlens.domain.enums import AnalysisProfile
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import utc_now


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    snapshot_id: UUID
    analysis_key: str
    algorithm_version: str
    analysis_config_hash: str
    analysis_profile: AnalysisProfile
    score: float | None
    confidence: float
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.score is not None and not 0 <= self.score <= 100:
            raise DomainError("Score must be between 0 and 100")
        if not 0 <= self.confidence <= 1:
            raise DomainError("Confidence must be between 0 and 1")
'@
$files['src/reviewlens/config/schemas.py'] = @'
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from reviewlens.domain.enums import AnalysisProfile, CacheMode, CardSort, Marketplace, ReviewSort


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AppConfig(ConfigModel):
    app_version: str = Field(min_length=1)
    algorithm_version: str = Field(min_length=1)
    normalization_version: str = Field(min_length=1)
    grouping_version: str = Field(min_length=1)
    var_dir: Path


class DatabaseConfig(ConfigModel):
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
    wb_api_token: SecretStr | None = None
    ozon_api_token: SecretStr | None = None
    ozon_client_id: SecretStr | None = None
    author_hmac_secret: SecretStr | None = None
'@
$files['src/reviewlens/config/loader.py'] = @'
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from reviewlens.config.schemas import Secrets, Settings
from reviewlens.domain.entities.job import JobSpec
from reviewlens.domain.exceptions import ConfigurationError, DomainError
from reviewlens.domain.value_objects import JobLimits


_FILES = {
    "app": "app.yaml", "database": "database.yaml", "cache": "cache.yaml",
    "collection": "collection.yaml", "grouping": "grouping.yaml", "analysis": "analysis.yaml",
    "scoring": "scoring.yaml", "semantic": "models.yaml", "logging": "logging.yaml",
    "wb": "marketplaces/wb.yaml", "ozon": "marketplaces/ozon.yaml",
}


def load_settings(root: Path | None = None) -> Settings:
    project = (root or Path.cwd()).resolve()
    data: dict[str, Any] = {}
    for key, name in _FILES.items():
        path = project / "config" / name
        try:
            payload = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            raise ConfigurationError(f"Cannot read config/{name}") from exc
        except (yaml.YAMLError, UnicodeError) as exc:
            raise ConfigurationError(f"Invalid YAML in config/{name}") from exc
        if not isinstance(payload, dict):
            raise ConfigurationError(f"Expected a mapping in config/{name}")
        data[key] = payload
    try:
        settings = Settings(_env_file=project / ".env", _env_file_encoding="utf-8-sig", **data)
    except ValidationError as exc:
        # Never display raw inputs: a misconfigured file may contain credentials.
        locations = [".".join(map(str, e["loc"])) for e in exc.errors(include_input=False)]
        raise ConfigurationError("Invalid settings: " + ", ".join(locations)) from None
    except ValueError:
        raise ConfigurationError("Invalid environment settings") from None
    report = validate_settings(settings, project)
    if not report.ok:
        raise ConfigurationError("; ".join(report.errors))
    return settings


@dataclass(frozen=True, slots=True)
class ValidationReport:
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_settings(settings: Settings, root: Path | None = None) -> ValidationReport:
    project = (root or Path.cwd()).resolve()
    var = (project / settings.app.var_dir).resolve()
    if not var.is_relative_to(project / "var"):
        return ValidationReport(("app.var_dir must stay inside project var/",))
    return ValidationReport()


def load_secrets(root: Path | None = None) -> Secrets:
    project = (root or Path.cwd()).resolve()
    return Secrets(_env_file=project / ".env", _env_file_encoding="utf-8-sig")


def resolve_job_settings(request: dict[str, Any], settings: Settings) -> JobSpec:
    from pydantic import TypeAdapter

    defaults = settings.collection.limits
    values = {
        "card_limit": defaults.default_cards, "review_limit": defaults.default_reviews,
        "min_reviews": defaults.default_min_reviews,
        "card_sort": settings.collection.sorting.default_card_sort,
        "review_sort": settings.collection.sorting.default_review_sort,
        "analysis_profile": settings.analysis.default_profile,
        "cache_mode": settings.cache.default_mode,
    }
    if set(request) - set(JobSpec.__dataclass_fields__):
        raise ConfigurationError("Unknown Job parameter")
    try:
        spec = TypeAdapter(JobSpec).validate_python(values | request)
        spec.validate(JobLimits(defaults.max_cards, defaults.max_reviews))
    except (ValidationError, DomainError):
        raise ConfigurationError("Invalid Job parameters") from None
    return spec
'@
$files['src/reviewlens/config/hashing.py'] = @'
import hashlib
import json

from reviewlens.config.schemas import Settings


def _digest(payload: object) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_analysis_config_hash(settings: Settings) -> str:
    payload = settings.model_dump(mode="json", include={"analysis", "scoring", "grouping", "semantic"})
    return _digest(payload)


def build_effective_config_hash(settings: Settings) -> str:
    # Credentials belong to the separate Secrets model, not Settings.
    return _digest(settings.model_dump(mode="json"))


def build_settings_snapshot(settings: Settings) -> str:
    """Serialize non-secret settings into an immutable string for Job/Run."""
    return json.dumps(settings.model_dump(mode="json"), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"), allow_nan=False)
'@
$files['src/reviewlens/observability/logging.py'] = @'
import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from reviewlens.config.schemas import LoggingConfig


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Log event names and safe metadata only, never source payloads or secrets.
        return json.dumps({"timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
                           "level": record.levelname, "logger": record.name,
                           "event": getattr(record, "event", "message"),
                           "message": record.getMessage()}, ensure_ascii=False)


def configure_logging(directory: Path, config: LoggingConfig) -> logging.Logger:
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("reviewlens")
    logger.setLevel(config.level)
    logger.propagate = False
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(console)
    for filename, level in (("app.log", config.level), ("errors.log", "ERROR")):
        handler = RotatingFileHandler(directory / filename, maxBytes=config.max_bytes,
                                      backupCount=config.backup_count, encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger
'@
$files['src/reviewlens/bootstrap.py'] = @'
import logging
from dataclasses import dataclass
from pathlib import Path

from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.observability.logging import configure_logging


@dataclass(frozen=True, slots=True)
class AppContext:
    root: Path
    settings: Settings
    logger: logging.Logger


def bootstrap(root: Path | None = None) -> AppContext:
    project = (root or Path.cwd()).resolve()
    settings = load_settings(project)
    var = (project / settings.app.var_dir).resolve()
    logger = configure_logging(var / "logs", settings.logging)
    return AppContext(project, settings, logger)
'@
$files['src/reviewlens/cli/doctor.py'] = @'
from pathlib import Path
from uuid import uuid4

from reviewlens.bootstrap import bootstrap
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import resolve_job_settings
from reviewlens.domain.entities.run import Run
from reviewlens.domain.enums import RunStatus


def run_doctor(root: Path) -> None:
    context = bootstrap(root)
    print("CONFIG OK")
    settings = context.settings
    spec = resolve_job_settings({"marketplaces": ["wb"], "input_type": "query",
                                 "input_value": "doctor"}, settings)
    digest = build_analysis_config_hash(settings)
    run = Run(uuid4(), 1, settings.app.algorithm_version, digest)
    completed = run.transition(RunStatus.RUNNING).transition(RunStatus.COMPLETED)
    if completed.finished_at is None or spec.min_reviews > spec.review_limit:
        raise RuntimeError("Core invariant check failed")
    print("CORE OK")
    context.logger.info("doctor completed", extra={"event": "doctor_ok"})
'@
$files['src/reviewlens/cli/app.py'] = @'
from pathlib import Path

import typer

from reviewlens.cli.doctor import run_doctor
from reviewlens.domain.exceptions import ConfigurationError

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """ReviewLens command-line interface."""


@app.command()
def doctor(root: Path = typer.Option(Path("."), "--root", help="Project directory")) -> None:
    """Check configuration and core without database or network access."""
    try:
        run_doctor(root)
    except ConfigurationError as exc:
        typer.echo(f"CONFIG ERROR: {exc}", err=True)
        raise typer.Exit(2) from None
    except Exception:
        typer.echo("CORE ERROR: local diagnostic failed", err=True)
        raise typer.Exit(1) from None
'@
$files['src/reviewlens/__main__.py'] = @'
from reviewlens.cli.app import app

if __name__ == "__main__":
    app()
'@
$files['config/app.yaml.example'] = @'
app_version: "0.1.0"
algorithm_version: "0.1.0"
normalization_version: "0.1.0"
grouping_version: "0.1.0"
var_dir: var
'@
$files['config/database.yaml.example'] = @'
pool_size: 5
max_overflow: 5
pool_timeout_seconds: 30
'@
$files['config/cache.yaml.example'] = @'
default_mode: auto
discovery_ttl_hours: 6
card_metadata_ttl_hours: 24
reviews_ttl_hours: 24
empty_result_ttl_minutes: 15
allow_stale_on_error: true
stale_data_requires_warning: true
analysis_cache_enabled: true
embedding_cache_enabled: true
'@
$files['config/collection.yaml.example'] = @'
limits:
  default_cards: 10
  max_cards: 100
  default_reviews: 200
  max_reviews: 5000
  default_min_reviews: 30
concurrency:
  max_marketplaces: 2
  max_cards_per_marketplace: 2
pagination:
  max_pages_per_scope: 100
  incremental_overlap_pages: 2
sorting:
  default_card_sort: relevance
  default_review_sort: newest
timeouts:
  connect_seconds: 10
  read_seconds: 30
retry:
  max_attempts: 3
  base_delay_seconds: 2
  max_delay_seconds: 30
'@
$files['config/grouping.yaml.example'] = @'
unknown_policy: separate
ambiguous_policy: block
variable_attributes: [color, size]
model_attributes: [brand, model_name, manufacturer_code, category]
category_rules: {}
'@
$files['config/analysis.yaml.example'] = @'
default_profile: standard
timezone: Europe/Moscow
short_text_max_tokens: 5
min_temporal_days: 14
zero_mad_min_absolute_deviation: 5
near_duplicates:
  simhash_bits: 64
  max_hamming_distance: 3
  minhash_permutations: 128
  jaccard_threshold: 0.80
  character_ngram: 3
  min_informative_tokens: 5
  min_cluster_size: 2
'@
$files['config/scoring.yaml.example'] = @'
weights:
  text_similarity: 0.35
  temporal: 0.25
  combined: 0.20
  text_form: 0.10
  rating: 0.05
  author: 0.05
  media: 0.00
review_weights:
  cluster: 0.45
  temporal: 0.20
  combined: 0.25
  author: 0.10
thresholds:
  exact_duplicate_ratio: {low: 0.05, high: 0.35}
  near_duplicate_ratio: {low: 0.10, high: 0.45}
  semantic_cluster_ratio: {low: 0.15, high: 0.50}
  short_review_ratio: {low: 0.30, high: 0.80}
  five_star_ratio: {low: 0.85, high: 1.00}
  burst_strength: {low: 3.5, high: 10.0}
  burst_ratio: {low: 0.15, high: 0.60}
  duplicate_burst_ratio: {low: 0.05, high: 0.35}
min_feature_coverage: 0.50
min_independent_feature_groups: 2
min_confidence: 0.20
target_sample_size: 100
score_boundaries: [25, 50, 75]
'@
$files['config/models.yaml.example'] = @'
# Stage 7: set a pinned revision before enabling semantic analysis.
enabled: false
model:
  name: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
  revision: REQUIRED_PINNED_REVISION
  dimensions: 384
  device: cpu
  normalize_embeddings: true
  batch_size: 32
  trust_remote_code: false
clustering:
  method: agglomerative
  linkage: complete
  similarity_threshold: 0.88
  min_cluster_size: 3
limits:
  max_reviews: 1000
  min_informative_tokens: 5
'@
$files['config/logging.yaml.example'] = @'
level: INFO
max_bytes: 10485760
backup_count: 5
'@
$files['config/marketplaces/wb.yaml.example'] = @'
code: wb
enabled: true
adapter_version: "0.1.0"
source:
  mode: synthetic
  base_urls: {}
  endpoints: {}
  allowed_hosts: []
  selectors: {}
  field_mapping: {}
  pagination: {}
  supported_card_sorts: []
  supported_review_sorts: []
network:
  requests_per_second: 0.5
  max_concurrent_requests: 1
  connect_timeout_seconds: 10
  read_timeout_seconds: 30
browser:
  enabled: false
  headless: true
  navigation_timeout_seconds: 30
'@
$files['config/marketplaces/ozon.yaml.example'] = @'
code: ozon
enabled: true
adapter_version: "0.1.0"
source:
  mode: synthetic
  base_urls: {}
  endpoints: {}
  allowed_hosts: []
  selectors: {}
  field_mapping: {}
  pagination: {}
  supported_card_sorts: []
  supported_review_sorts: []
network:
  requests_per_second: 0.5
  max_concurrent_requests: 1
  connect_timeout_seconds: 10
  read_timeout_seconds: 30
browser:
  enabled: false
  headless: true
  navigation_timeout_seconds: 30
'@
$files['.env.example'] = @'
# Optional in stage 1. Copy to .env and populate only when needed.
REVIEWLENS_DB_PASSWORD=
REVIEWLENS_WB_API_TOKEN=
REVIEWLENS_OZON_API_TOKEN=
REVIEWLENS_OZON_CLIENT_ID=
REVIEWLENS_AUTHOR_HMAC_SECRET=
# Example non-secret override:
# REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS=10
'@
$files['tests/conftest.py'] = @'
from pathlib import Path
import shutil

import pytest


@pytest.fixture
def config_root(tmp_path: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / "config"
    for template in source.rglob("*.yaml.example"):
        relative = template.relative_to(source)
        target = tmp_path / "config" / relative.with_suffix("")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(template, target)
    return tmp_path
'@
$files['tests/unit/test_config.py'] = @'
from pathlib import Path

import pytest

from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings, resolve_job_settings
from reviewlens.domain.exceptions import ConfigurationError


def test_yaml_and_environment_priority(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings(config_root).collection.limits.default_cards == 10
    (config_root / ".env").write_text("REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS=11\n")
    assert load_settings(config_root).collection.limits.default_cards == 11
    monkeypatch.setenv("REVIEWLENS_COLLECTION__LIMITS__DEFAULT_CARDS", "12")
    settings = load_settings(config_root)
    spec = resolve_job_settings({"marketplaces": ["wb"], "input_type": "query",
                                 "input_value": "test", "card_limit": 13}, settings)
    assert settings.collection.limits.default_cards == 12
    assert spec.card_limit == 13


def test_invalid_configuration(config_root: Path) -> None:
    path = config_root / "config/collection.yaml"
    path.write_text(path.read_text().replace("default_min_reviews: 30", "default_min_reviews: 300"))
    with pytest.raises(ConfigurationError):
        load_settings(config_root)


def test_analysis_hash(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = build_analysis_config_hash(load_settings(config_root))
    monkeypatch.setenv("REVIEWLENS_DB_PASSWORD", "test-only-not-a-real-secret")
    assert build_analysis_config_hash(load_settings(config_root)) == first
    monkeypatch.setenv("REVIEWLENS_SCORING__TARGET_SAMPLE_SIZE", "200")
    assert build_analysis_config_hash(load_settings(config_root)) != first
'@
$files['tests/unit/test_domain.py'] = @'
from dataclasses import replace
from uuid import uuid4

import pytest

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.job import JobSpec
from reviewlens.domain.entities.product_group import ProductGroup
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.run import Run
from reviewlens.domain.entities.snapshot import Snapshot
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import (
    AnalysisProfile, CacheMode, CardSort, GroupingStatus, InputType, Marketplace, ReviewSort, RunStatus,
)
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import CardIdentity, JobLimits


def test_job_limits() -> None:
    spec = JobSpec((Marketplace.WB,), InputType.QUERY, "test", 10, 200, 30,
                   CardSort.RELEVANCE, ReviewSort.NEWEST, AnalysisProfile.STANDARD, CacheMode.AUTO)
    limits = JobLimits(100, 5000)
    spec.validate(limits)
    with pytest.raises(DomainError):
        replace(spec, min_reviews=201).validate(limits)
    with pytest.raises(DomainError):
        replace(spec, marketplaces=(Marketplace.WB, Marketplace.OZON),
                input_type=InputType.PRODUCT_URL).validate(limits)


def test_run_state_machine() -> None:
    pending = Run(uuid4(), 1, "test", "digest")
    running = pending.transition(RunStatus.RUNNING)
    complete = running.transition(RunStatus.COMPLETED)
    assert pending.status == RunStatus.PENDING
    assert running.started_at is not None and complete.finished_at is not None
    with pytest.raises(DomainError):
        complete.transition(RunStatus.RUNNING)


def test_group_membership() -> None:
    card = Card(CardIdentity(Marketplace.WB, "1"), "Synthetic", "")
    variant = Variant(Marketplace.WB, "2", card.id, "Synthetic")
    group = ProductGroup(card.id, uuid4(), "model", (variant.id,), GroupingStatus.CONFIRMED, 1)
    group.validate_membership(card, (variant,))
    with pytest.raises(DomainError):
        group.validate_membership(card, (replace(variant, marketplace=Marketplace.OZON),))


def test_review_rating_and_snapshot_uniqueness() -> None:
    with pytest.raises(DomainError):
        ReviewRevision(uuid4(), 1, uuid4(), "hash", "test", rating=6)
    revision = uuid4()
    with pytest.raises(DomainError):
        Snapshot(uuid4(), uuid4(), (revision, revision), ReviewSort.NEWEST, "hash")
'@
$files['tests/unit/test_doctor.py'] = @'
from pathlib import Path
import socket

import pytest
from typer.testing import CliRunner

from reviewlens.cli.app import app


def test_doctor_without_network(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError("Unexpected network operation")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    result = CliRunner().invoke(app, ["doctor", "--root", str(config_root)])
    assert result.exit_code == 0, result.output
    assert "CONFIG OK" in result.output and "CORE OK" in result.output
    assert (config_root / "var/logs/app.log").is_file()


def test_doctor_missing_config(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["doctor", "--root", str(tmp_path)])
    assert result.exit_code == 2
    assert "CONFIG ERROR" in result.output
'@
$files['scripts/smoke_test.ps1'] = @'
# Stage 1 local smoke test. Later stages extend this script.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run install_dependencies.ps1 first.' }
Push-Location -LiteralPath $Root
try {
    & $python -m reviewlens doctor
    if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
} finally { Pop-Location }
'@
$files['.github/workflows/ci.yml'] = @'
name: Stage 1 checks
on: [push, pull_request]
jobs:
  core:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --locked --group dev
      - shell: pwsh
        run: |
          Get-ChildItem config -Recurse -Filter '*.yaml.example' | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination ($_.FullName -replace '\.example$', '')
          }
          uv run --no-sync python -m reviewlens doctor
          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
          uv run --no-sync python -m pytest tests/unit -q
          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
          uv run --no-sync ruff check src tests
          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
'@
$files['.vscode/settings.json.example'] = @'
{
  "python.defaultInterpreterPath": "${workspaceFolder}/.venv/Scripts/python.exe",
  "python.testing.pytestEnabled": true,
  "python.testing.pytestArgs": [
    "tests/unit"
  ]
}
'@
$files['.vscode/launch.json.example'] = @'
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "ReviewLens: doctor",
      "type": "debugpy",
      "request": "launch",
      "module": "reviewlens",
      "args": [
        "doctor"
      ],
      "cwd": "${workspaceFolder}",
      "console": "integratedTerminal"
    }
  ]
}
'@

# Compare generated files ignoring line-ending differences, but not code changes.
function Normalize-Text([string]$Text) {
    return (($Text -replace "`r`n", "`n") -replace "`r", "`n").TrimEnd("`n") + "`n"
}
function Assert-SafePath([string]$Relative) {
    # Reject links/reparse points along the destination path, including junctions.
    $cursor = $Root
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
# Only local YAML files are copied. Existing local settings are never replaced.
$localFiles = [ordered]@{}
foreach ($relative in $files.Keys) {
    if ($relative -like 'config/*.yaml.example') {
        $localFiles[$relative.Substring(0, $relative.Length - '.example'.Length)] = $files[$relative]
    }
}
$plan = [ordered]@{}
$conflicts = @()
foreach ($relative in $files.Keys) {
    Assert-SafePath $relative
    $path = Join-Path $Root $relative
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Not a file: $path" }
        $existing = [System.IO.File]::ReadAllText($path)
        if ((Normalize-Text $existing) -ceq (Normalize-Text $files[$relative])) {
            Write-Host "UNCHANGED $relative"
            continue
        }
        if (-not [string]::IsNullOrWhiteSpace($existing)) {
            $conflicts += $relative
            continue
        }
    }
    $plan[$relative] = Normalize-Text $files[$relative]
}
foreach ($relative in $localFiles.Keys) {
    Assert-SafePath $relative
    $path = Join-Path $Root $relative
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Not a file: $path" }
        if (-not [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($path))) {
            Write-Host "PRESERVED $relative"
            continue
        }
    }
    $plan[$relative] = Normalize-Text $localFiles[$relative]
}
if ($conflicts.Count -gt 0) {
    $conflicts | ForEach-Object { Write-Host "CONFLICT $_" -ForegroundColor Yellow }
    throw 'Non-empty changed files found. No project files were written. Review conflicts before retrying.'
}
# Write only absent or empty files. Recheck inside an exclusive file handle.
foreach ($relative in $plan.Keys) {
    Assert-SafePath $relative
    $path = Join-Path $Root $relative
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($path))
    $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::OpenOrCreate,
        [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    try {
        if ($stream.Length -gt 0) {
            $reader = [System.IO.StreamReader]::new($stream, $utf8, $true, 1024, $true)
            try { $current = $reader.ReadToEnd() } finally { $reader.Dispose() }
            if (-not [string]::IsNullOrWhiteSpace($current)) {
                throw "File changed during installation: $relative"
            }
        }
        $bytes = $utf8.GetBytes($plan[$relative])
        $stream.Position = 0
        $stream.SetLength(0)
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }
    Write-Host "WRITTEN $relative"
}
Write-Host "STAGE 1 FILES READY: $Root ($($plan.Count) written)" -ForegroundColor Green
if ($SkipChecks) {
    Write-Host 'Checks skipped. Stage 1 is not yet verified.' -ForegroundColor Yellow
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
    Write-Host 'STAGE 1 OK' -ForegroundColor Green
} finally { Pop-Location }
