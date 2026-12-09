"""Web view model built from the same metric display helpers as exports."""

from reviewlens.analysis.content_metrics import ABSA_METRICS
from reviewlens.application.serialization import public_data
from reviewlens.collection.marketplaces.wb.observations import safe_image
from reviewlens.presentation.product import display_sku, product_link
from reviewlens.presentation.web.reviews import matching_reviews
from reviewlens.reporting.card_assessment import assessment
from reviewlens.reporting.dashboard_style import metric_assessment
from reviewlens.reporting.display import (
    Metric,
    collection_status,
    content_method,
    content_metrics,
    group_metrics,
    model_name,
    overview,
    report_status,
)
from reviewlens.reporting.labels import FEATURE_NAMES, REASON_NAMES


def styled(metrics, card, scope=-1):
    keys = {title: key for key, title in FEATURE_NAMES.items()}
    keys.update({details[0]: key for key, details in ABSA_METRICS.items()})
    keys["Отзывы без текста"] = "no_text_ratio"
    result = []
    for metric in metrics:
        data = public_data(metric)
        if matching_reviews(card, scope, metric):
            data["review_scope"] = scope
        if metric.percent:
            title = metric.title.removesuffix(" (выборка)")
            value = None if metric.value is None else 100 * metric.value
            label, color = metric_assessment(title, value, keys.get(title))
            data.update(qualitative=label, tone={"#16a34a": "good", "#dc2626": "bad", "#d97706": "mid"}.get(color.lower(), "neutral"))
        result.append(data)
    return result


def dashboard(result):
    report = public_data(result)
    cards = []
    for original, card in zip(result.cards, report["cards"], strict=True):
        groups = card["result"]["groups"]
        verdict, color, explanation = assessment(original)
        metadata = original.product_metadata or {}
        sku = display_sku(original)
        product = {
            "title": metadata.get("title") or original.title,
            "sku": sku,
            "link": product_link(report["marketplace"], sku) if original.source != "synthetic" else "",
            "image": safe_image(metadata.get("image_url")) if original.image_online else None,
            "variant": original.selected_variant or metadata.get("variant"),
            "price": metadata.get("price"),
        }
        group_views = []
        for i, group in enumerate(groups):
            metrics = list(group_metrics(card, i, dashboard=True))
            if len(groups) > 1:
                score = group.get("score")
                metrics.insert(0, Metric("Индекс оригинальности модели", None if score is None else 1 - score / 100, True,
                                         note="Обратная оценка аномалий для этой модели."))
            reason = group.get("reason")
            group_views.append({"name": "" if original.source in ("playwright-dom", "saved-dom") else model_name(group),
                                "reason": REASON_NAMES.get(reason, reason), "metrics": styled(metrics, original, i)})
        cards.append({
            "product": product,
            "overview": styled(overview(card), original),
            "assessment": {"title": verdict, "note": explanation,
                           "tone": {"#15803d": "good", "#b91c1c": "bad", "#facc15": "mid"}[color]},
            "groups": group_views,
            "content": styled(content_metrics(card.get("content_metrics")), original),
            "method": content_method(card.get("content_metrics")),
            "coverage": collection_status(card),
        })
    return {"status": report_status(report), "cards": cards}
