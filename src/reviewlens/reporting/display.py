"""Use the same labels, units and denominators in human-readable exports."""

from dataclasses import dataclass

from reviewlens.analysis.content_metrics import ABSA_METRICS, aspect_counts
from reviewlens.reporting.labels import (
    DESCRIPTIONS,
    FEATURE_NAMES,
    REASON_NAMES,
    SOURCE_NAMES,
    STOP_NAMES,
)


@dataclass(frozen=True, slots=True)
class Metric:
    title: str
    value: int | float | None
    percent: bool = False
    numerator: int | None = None
    denominator: int | None = None
    note: str = ""
    key: str | None = None

    @property
    def display_value(self) -> str:
        if self.value is None:
            return "н/д"
        if self.percent:
            return f"{self.value:.1%}".replace(".", ",")
        return f"{self.value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def report_status(report):
    source = SOURCE_NAMES.get(report["source"], report["source"])
    return f"{source} · частичная выборка" if report["partial"] else source


def collection_status(card):
    reason = card["stop_reason"]
    return STOP_NAMES.get(reason, reason) or ("Пул исчерпан" if card["exhausted"] else "н/д")


def overview(card):
    score = card["result"]["score"]
    risk = score / 100 if score is not None else None
    return (
        Metric("Индекс оригинальности", None if risk is None else 1 - risk, True,
               note="Высокое значение означает меньше выявленных аномалий, но не гарантирует подлинность."),
        Metric("Выраженность аномалий", risk, True,
               note="Максимальная оценка аномалий среди моделей. Высокое значение означает больше подозрительных паттернов, а не доказанную накрутку."),
        Metric("Отзывов", card["reviews"], note="Количество отзывов в анализируемой выборке.", key="review_count"),
    )


def content_method(content):
    if not content:
        return "н/д"
    method = content["method"]
    version = content.get("model_version")
    if method == "absa":
        truncated = content.get("truncated", 0)
        return f"{version} · исключено длинных текстов: {truncated}" if truncated else version
    if method == "absa_unavailable":
        return f"Модель {version or ''} недоступна. {content.get('model_message') or ''}".strip()
    return {
        "rules": "Фразовые правила",
        "rules_and_embeddings": "Фразовые правила и локальная модель сходства",
        "no_text": "В выборке нет текстов",
    }.get(method, method)


def content_metrics(content):
    if not content:
        return
    blank = content["no_text_ratio"]
    total, with_text = content["total"], content["with_text"]
    yield Metric("Отзывы без текста", blank, True, total - with_text, total, key="no_text_ratio")
    if content["method"] == "absa":
        for key, (title, _, _) in ABSA_METRICS.items():
            numerator, denominator = aspect_counts(content["head_counts"], key)
            yield Metric(title, numerator / denominator if denominator else None, True,
                         numerator, denominator, f"Определённые ответы модели среди {with_text} текстовых отзывов.", key)
    elif content["method"] in ("rules", "rules_and_embeddings"):
        for key in ("size_mismatch_ratio", "quality_issue_ratio", "quality_positive_ratio"):
            value = content[key]
            yield Metric(ABSA_METRICS[key][0], value, True,
                         round(value * with_text) if value is not None else None,
                         with_text if value is not None else None, key=key)


def group_metrics(card, index, *, dashboard=False):
    group = card["result"]["groups"][index]
    observations = card.get("temporal_observations") or ()
    observed = observations[index] if index < len(observations) else {}
    for key, feature in group["features"].items():
        if key == "repeat_author_ratio":
            continue
        if dashboard and (key in ("semantic_cluster_count", "near_duplicate_ratio", "burst_ratio", "duplicate_burst_ratio")
                          or (key == "burst_strength" and not card["all_reviews"])):
            continue
        title = FEATURE_NAMES.get(key, key)
        explanation = DESCRIPTIONS.get(key, "")
        is_ratio = key.endswith("_ratio")
        if key == "short_review_ratio" and card.get("short_text_max_tokens") is not None:
            explanation = f"Не более {card['short_text_max_tokens']} слов. В долю входят текстовые отзывы."
        sample = observed.get(key)
        if sample and sample["value"] is not None:
            yield Metric(f"{title} (выборка)", sample["value"], is_ratio, sample["numerator"],
                         sample["denominator"], "Наблюдение по доступным датам, вне индекса оригинальности.", key)
            if dashboard:
                continue
        yield Metric(title, feature["value"], is_ratio, feature["numerator"], feature["denominator"], explanation, key)


def group_details(group):
    return (
        Metric("Отзывов", group["sample_size"]),
        Metric("Выраженность аномалий", None if group["score"] is None else group["score"] / 100, True,
               note=REASON_NAMES.get(group["reason"], group["reason"] or "")),
        Metric("Достаточность данных", group["confidence"], True),
        Metric("Покрытие признаков", group["coverage"], True),
    )


def model_name(group):
    return " / ".join(part for part in group["model"] if part) or "Без названия"
