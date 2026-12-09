import re
from enum import StrEnum


class Marketplace(StrEnum):
    WB = "wb"

    @classmethod
    def _missing_(cls, value):
        # Open identifier, not automatic activation of a source. Registry validates registration.
        if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", value):
            member = str.__new__(cls, value)
            member._name_ = value
            member._value_ = value
            return member
        return None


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
