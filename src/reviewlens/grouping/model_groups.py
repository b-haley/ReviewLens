from dataclasses import dataclass
from uuid import UUID

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant


@dataclass(frozen=True, slots=True)
class ModelSample:
    key: tuple[str, str, str]
    variant_ids: tuple[UUID, ...]
    revisions: tuple[ReviewRevision, ...]


def partition_models(
    card: Card, variants: tuple[Variant, ...], revisions: tuple[ReviewRevision, ...],
) -> tuple[tuple[ModelSample, ...], int]:
    groups: dict[tuple[str, str, str], list[UUID]] = {}
    membership: dict[UUID, tuple[str, str, str]] = {}
    seen: set[UUID] = set()
    for variant in variants:
        if (variant.card_id != card.id or variant.marketplace != card.identity.marketplace
                or variant.id in seen):
            raise ValueError("Invalid variant membership")
        seen.add(variant.id)
        brand = (variant.brand or "").strip().casefold()
        model = (variant.model_name or "").strip().casefold()
        code = (variant.manufacturer_code or "").strip().casefold()
        if card.identity.external_card_id.startswith("live:sku:") and variant.external_product_id:
            # Strict SKU grouping: no inference that different SKUs share one model.
            key = (brand or "неизвестный бренд", f"Артикул {variant.external_product_id}", variant.external_product_id)
        else:
            if not brand or not model:
                continue
            key = (brand, model, code)
        membership[variant.id] = key
        groups.setdefault(key, []).append(variant.id)
    assigned: dict[tuple[str, str, str], list[ReviewRevision]] = {k: [] for k in groups}
    review_ids: set[UUID] = set()
    unknown = 0
    for revision in revisions:
        if revision.card_id_at_collection != card.id or revision.review_id in review_ids:
            raise ValueError("Cross-card or duplicate review revision")
        review_ids.add(revision.review_id)
        key = membership.get(revision.variant_id_at_collection) if revision.variant_id_at_collection else None
        if key is None:
            unknown += 1
        else:
            assigned[key].append(revision)
    return tuple(ModelSample(k, tuple(groups[k]), tuple(assigned[k])) for k in sorted(groups)), unknown
