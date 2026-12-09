"""ABSA metrics and the partial labels a user can submit for a review."""

import re
from dataclasses import dataclass
from uuid import UUID

from .absa import Prediction

ABSA_METRICS = {
    "size_mismatch_ratio": ("Несоответствие размеру", "size", ("runs_small", "runs_large", "mixed")),
    "quality_issue_ratio": ("Жалобы на качество", "quality", ("negative", "mixed")),
    "quality_positive_ratio": ("Положительные отзывы о качестве", "quality", ("positive", "mixed")),
    "negative_feedback_ratio": ("Отзывы с негативными замечаниями", "contains_negative", ("true",)),
    "completeness_issue_ratio": ("Проблемы с комплектацией", "completeness", ("incomplete", "wrong", "mixed")),
    "delivery_issue_ratio": ("Жалобы на доставку", "delivery", ("negative", "mixed")),
    "packaging_issue_ratio": ("Жалобы на упаковку", "packaging", ("negative", "mixed")),
}

_ASPECT = {
    "positive": "Похвала", "negative": "Жалоба", "mixed": "И похвала, и жалоба",
    "neutral": "Упомянуто без оценки", "not_mentioned": "Не упоминается",
}
LABEL_SECTIONS = {
    "quality": ("Качество", _ASPECT),
    "size": ("Размер", {
        "fits": "Соответствует размеру", "runs_small": "Маломерит", "runs_large": "Большемерит",
        "mixed": "Несоответствие без однозначного направления", "neutral": "Упомянут без оценки",
        "not_mentioned": "Не упоминается",
    }),
    "completeness": ("Комплектация", {
        "complete": "Полная", "incomplete": "Неполная", "wrong": "Неверная",
        "mixed": "Смешанная оценка", "neutral": "Упомянута без оценки", "not_mentioned": "Не упоминается",
    }),
    "delivery": ("Доставка", _ASPECT),
    "packaging": ("Упаковка", _ASPECT),
    "contains_negative": ("Негативные замечания", {True: "Есть", False: "Нет"}),
}
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zа-яё]{2,}", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+7|8)[ -]?\(?\d{3}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\w)")


def review_text(review) -> str:
    original = getattr(review, 'text_original', None) or ''
    normalized = getattr(review, 'text_normalized', None) or ''
    return original.strip() or normalized.strip()


def redact_review_text(text: str) -> str:
    return _PHONE.sub("[телефон]", _EMAIL.sub("[электронная почта]", text.replace("\x00", "")))


@dataclass(frozen=True, slots=True)
class ReviewFeedback:
    id: UUID
    revision_id: UUID
    product_sku: int
    text: str
    model_version: str
    rejected_metric: str
    prediction: Prediction
    labels: dict[str, str | bool]

    def __post_init__(self):
        if self.product_sku <= 0 or not self.text.strip() or not self.model_version or self.prediction.truncated:
            raise ValueError("Invalid review feedback")
        _, head, classes = ABSA_METRICS[self.rejected_metric]
        predicted = self.prediction.labels.get(head)
        if isinstance(predicted, bool):
            predicted = str(predicted).lower()
        if head in self.prediction.uncertain or predicted not in classes:
            raise ValueError("The review was not included in this metric by ABSA")
        for key, value in self.labels.items():
            if key not in LABEL_SECTIONS or value not in LABEL_SECTIONS[key][1]:
                raise ValueError("Invalid feedback label")
            if key == "contains_negative" and type(value) is not bool:
                raise ValueError("Invalid negative feedback label")

    @property
    def text_for_storage(self) -> str:
        return redact_review_text(self.text)
