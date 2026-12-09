"""Transport-neutral analysis request and result contracts."""
from dataclasses import dataclass, field
from uuid import UUID

from reviewlens.analysis.absa import Prediction
from reviewlens.analysis.content_metrics import ContentMetrics
from reviewlens.domain.enums import Marketplace
from reviewlens.scoring.statistical import CardScore


@dataclass(frozen=True, slots=True)
class AnalysisRequest:
    marketplace: Marketplace
    value: str
    by_url: bool
    card_limit: int
    review_limit: int
    showcase: bool = False
    live: bool = False
    source_mode: str | None = None
    all_reviews: bool = False
    show_browser: bool = True


@dataclass(frozen=True, slots=True)
class CardView:
    title: str
    reviews: int
    variants: int
    exhausted: bool
    result: CardScore
    source: str = "synthetic"
    stop_reason: str | None = None
    source_pool: int | None = None
    source_total: int | None = None
    unattributed: int = 0
    other_sku: int = 0
    collected_at: str | None = None
    captcha_presentations: int = 0
    content_metrics: ContentMetrics | None = None
    all_reviews: bool = False
    short_text_max_tokens: int | None = None
    target_sample_size: int | None = None
    product_metadata: dict[str, str] | None = None
    image_online: bool = False
    product_sku: int | None = None
    review_evidence: dict | None = field(default=None, compare=False, repr=False)
    temporal_observations: tuple[dict, ...] | None = None
    dated_reviews: int | None = None
    photo_known: int | None = None
    collection_seconds: float | None = field(default=None, compare=False)
    analysis_seconds: float | None = field(default=None, compare=False)
    review_model_decisions: dict[UUID, Prediction] | None = field(default=None, compare=False, repr=False)
    selected_variant: str | None = None
    selected_variant_sku: int | None = None


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    marketplace: Marketplace
    algorithm_version: str
    cards: tuple[CardView, ...]
    source: str = "synthetic"
    warning: str = ""
    partial: bool = False
    elapsed_seconds: float | None = field(default=None, compare=False)
    collection_seconds: float | None = field(default=None, compare=False)
    analysis_seconds: float | None = field(default=None, compare=False)



# Legacy public name kept for compatibility.
DesktopResult = AnalysisReport
