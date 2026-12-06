"""Task completion is distinct from confirmed coverage of the entire source."""


def collection_complete(*, count: int, limit: int, all_reviews: bool,
                        exhausted: bool, reason: str | None) -> bool:
    """Never promote blocked, interrupted or unverified results to complete."""
    if count <= 0:
        return False
    if exhausted and reason in ("requested_limit", "source_coverage_unknown", "source_exhausted", "exhausted", "no_growth"):
        return True
    return not all_reviews and reason == "requested_limit" and count >= limit
