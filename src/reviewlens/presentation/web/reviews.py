"""Review evidence and corrections scoped to a completed Web analysis."""

from uuid import NAMESPACE_URL, uuid5

from reviewlens.analysis.review_feedback import (
    ABSA_METRICS,
    LABEL_SECTIONS,
    ReviewFeedback,
    redact_review_text,
    review_text,
)
from reviewlens.application.serialization import public_data
from reviewlens.reporting.display import content_metrics, group_metrics, overview


def matching_reviews(card, scope, metric):
    if not metric.key or metric.value is None:
        return ()
    reviews = (card.review_evidence or {}).get((scope, metric.key)) or ()
    expected = metric.value if metric.key == "review_count" else metric.numerator
    if expected is not None and expected != len(reviews):
        return ()
    return reviews


def reviews_for_metric(card, scope, key):
    data = public_data(card)
    if scope == -1:
        metrics = (*overview(data), *content_metrics(data.get("content_metrics")))
    elif 0 <= scope < len(card.result.groups):
        metrics = group_metrics(data, scope, dashboard=True)
    else:
        return ()
    metric = next((metric for metric in metrics if metric.key == key), None)
    return matching_reviews(card, scope, metric) if metric is not None else ()


def feedback_sections():
    return [
        {"key": key, "title": title, "choices": [{"value": value, "label": label} for value, label in choices.items()]}
        for key, (title, choices) in LABEL_SECTIONS.items()
    ]


def can_correct(card, scope, key, review):
    if scope != -1 or key not in ABSA_METRICS or not card.product_sku or not review_text(review):
        return False
    content = card.content_metrics
    prediction = (card.review_model_decisions or {}).get(review.id)
    if not content or content.method != "absa" or not content.model_version or not prediction or prediction.truncated:
        return False
    _, head, classes = ABSA_METRICS[key]
    label = prediction.labels.get(head)
    return head not in prediction.uncertain and (str(label).lower() if isinstance(label, bool) else label) in classes


def review_row(card, scope, key, review, submitted):
    return {
        "id": str(review.id),
        "text": redact_review_text(review_text(review)),
        "rating": review.rating,
        "date": review.published_at.date().isoformat() if review.published_at else None,
        "has_photo": review.has_photo,
        "can_correct": can_correct(card, scope, key, review),
        "submitted": submitted,
    }


def build_feedback(run_id, card, key, review, labels):
    defaults = {head: False if head == "contains_negative" else "not_mentioned" for head in LABEL_SECTIONS}
    return ReviewFeedback(
        uuid5(NAMESPACE_URL, f"reviewlens:{run_id}:{review.id}"), review.id, card.product_sku,
        review_text(review), card.content_metrics.model_version, key, card.review_model_decisions[review.id],
        defaults | labels,
    )
