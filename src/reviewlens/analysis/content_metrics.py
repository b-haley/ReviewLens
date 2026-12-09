"""Product feedback metrics, separate from fraud scoring."""

import re
from dataclasses import dataclass

from reviewlens.analysis.absa import AbsaService, AbsaUnavailable
from reviewlens.analysis.review_feedback import ABSA_METRICS


@dataclass(frozen=True, slots=True)
class ContentMetrics:
    total: int
    with_text: int
    no_text_ratio: float | None
    size_mismatch_ratio: float | None
    quality_issue_ratio: float | None
    quality_positive_ratio: float | None
    method: str = "rules"
    model_version: str | None = None
    model_message: str | None = None
    head_counts: dict[str, dict[str, int]] | None = None
    truncated: int = 0


def aspect_counts(head_counts, key):
    _, head, labels = ABSA_METRICS[key]
    counts = head_counts.get(head, {})
    return sum(counts.get(value, 0) for value in labels), sum(counts.values())


def _label_key(value: str | bool) -> str:
    return str(value).lower() if isinstance(value, bool) else value


async def analyze_model_content(service: AbsaService, revisions, *, progress, evidence=None, decisions=None):
    written, blank = [], []
    for revision in revisions:
        text = (revision.text_original or "").strip() or (revision.text_normalized or "").strip()
        if text:
            written.append((text, revision))
        else:
            blank.append(revision)
    total, with_text = len(written) + len(blank), len(written)
    no_text_ratio = _ratio(len(blank), total)
    if evidence is not None and total:
        evidence[-1, "no_text_ratio"] = tuple(blank)
    if not written:
        return ContentMetrics(total, 0, no_text_ratio, None, None, None, "no_text", service.version)
    try:
        predictions = await service.predict([text for text, _ in written], progress)
    except AbsaUnavailable as exc:
        return ContentMetrics(total, with_text, no_text_ratio, None, None, None,
                              "absa_unavailable", service.version, str(exc))

    counts: dict[str, dict[str, int]] = {}
    matching = {key: [] for key in ABSA_METRICS}
    truncated = 0
    for (_, revision), prediction in zip(written, predictions, strict=True):
        if prediction.truncated:
            truncated += 1
            continue
        labels = {head: _label_key(value) for head, value in prediction.labels.items()
                  if head not in prediction.uncertain}
        if decisions is not None:
            decisions[revision.id] = prediction
        for head, value in labels.items():
            head_counts = counts.setdefault(head, {})
            head_counts[value] = head_counts.get(value, 0) + 1
        if evidence is not None:
            for key, (_, head, values) in ABSA_METRICS.items():
                if labels.get(head) in values:
                    matching[key].append(revision)
    if evidence is not None:
        evidence.update({(-1, key): tuple(reviews) for key, reviews in matching.items()})

    return ContentMetrics(
        total, with_text, no_text_ratio,
        _ratio(*aspect_counts(counts, "size_mismatch_ratio")),
        _ratio(*aspect_counts(counts, "quality_issue_ratio")),
        _ratio(*aspect_counts(counts, "quality_positive_ratio")),
        "absa", service.version, head_counts=counts, truncated=truncated,
    )


_CLOTHING = re.compile(
    r'\b(?:одежд\w*|джинс\w*|брюк\w*|штан\w*|футболк\w*|рубаш\w*|плать\w*|'
    r'юбк\w*|куртк\w*|пуховик\w*|пальто|толстовк\w*|худи|свитер\w*|кофт\w*|'
    r'шорт\w*|леггинс\w*|лосин\w*|костюм\w*|блуз\w*|топ|бель[еёя]|'
    r'купальник\w*|бюстгальтер\w*|трус\w*|носк\w*|носки|обув\w*|кроссовк\w*|'
    r'ботин\w*|сапог\w*|туф\w*|сандал\w*|кед\w*|тапоч\w*|пижам\w*|'
    r'жилет\w*|пиджак\w*|ветровк\w*|комбинезон\w*|майк\w*|колгот\w*)\b'
)
_FIT = re.compile(
    r'\b(?:маломер\w*|большемер\w*|размер\w*\s+не\s+(?:совпада\w*|соответству\w*|подош[её]л\w*)|'
    r'не\s+соответству\w*\s+(?:заявленному\s+)?размер\w*|не\s+в\s+размер|'
    r'неверн\w*\s+размер\w*|(?:слишком\s+)(?:тесн\w*|свободн\w*)|'
    r'(?:на\s+)?(?:один|два|три|1|2|3)\s+размер\w*\s+(?:меньше|больше)|'
    r'на\s+размер\s+(?:меньше|больше)|размерн\w*\s+сетк\w*\s+не\s+соответству\w*)\b'
)
_ISSUE = re.compile(
    r'\b(?:(?:плох\w*|ужасн\w*|низк\w*|отвратительн\w*)\s+качеств\w*|'
    r'качеств\w*\s+(?:плох\w*|ужасн\w*|низк\w*|отвратительн\w*|не\s+устро\w*)|'
    r'некачествен\w*|брак\w*|дефект\w*|сломал\w*|сломался|сломалась|'
    r'швы\s+(?:разошл\w*|крив\w*)|крив\w*\s+шв\w*|торчат\s+нитки|'
    r'после\s+стирки\s+(?:сел\w*|полинял\w*|растянул\w*)|'
    r'быстро\s+(?:порвал\w*|сломал\w*|износил\w*|облез\w*)|'
    r'развалил\w*|не\s+работа\w*)\b'
)
_POSITIVE = re.compile(
    r'\b(?:(?:хорош\w*|отличн\w*|высок\w*|прекрасн\w*|превосходн\w*)\s+качеств\w*|'
    r'качеств\w*\s+(?:хорош\w*|отличн\w*|высок\w*|прекрасн\w*|на\s+высоте)|'
    r'качествен\w*\s+(?:товар\w*|материал\w*|ткан\w*|сборк\w*)|'
    r'ровн\w*\s+шв\w*|сшит\w*\s+аккуратно|добротн\w*|'
    r'без\s+(?:брак\w*|дефект\w*))\b'
)
# The pinned multilingual embedding model can expand the explicit matches.
# Heuristic thresholds require validation on labeled marketplace feedback.
_TOPICS = (
    (
        ('одежда оказалась тесной и не соответствует указанному размеру',
         'вещь слишком велика для заявленного размера', 'товар маломерит, нужен размер больше'),
        ('размер одежды полностью соответствует таблице, сидит хорошо',
         'товар пришел нужного размера', 'отзыв о цвете и доставке товара'),
    ),
    (
        ('товар низкого качества, быстро сломался', 'материал плохой, вещь развалилась',
         'изделие имеет заводской дефект, плохо изготовлено'),
        ('товар качественный, без брака и дефектов', 'покупка понравилась, хорошее качество',
         'отзыв про доставку, упаковку или цену товара'),
    ),
    (
        ('отличное качество изготовления, добротный материал', 'товар хорошо сделан и надежный',
         'изделие качественное, аккуратная обработка'),
        ('плохое качество, товар быстро сломался', 'товар имеет брак или дефекты',
         'отзыв про доставку, упаковку или цену товара'),
    ),
)
_FIT_OK = re.compile(r'\b(?:не\s+(?:маломер\w*|большемер\w*)|(?:идет|идут|точно)\s+в\s+размер|размер\w*\s+соответству\w*)\b')
_QUALITY_OK = re.compile(r'\b(?:нет|без)\s+(?:\w+\s+)?(?:брак\w*|дефект\w*)\b')
_SEMANTIC_MIN = 0.80
_SEMANTIC_MARGIN = 0.12

_NEGATION = re.compile(r'\b(?:не|нет|без|никаких|никакого|никакой)\s+(?:\w+\s+)?$')


def _normalize(value: str) -> str:
    return ' '.join(value.casefold().replace('ё', 'е').split())


def _mentions(pattern: re.Pattern, text: str) -> bool:
    for match in pattern.finditer(text):
        # Avoid e.g. "не маломерит", "нет брака", "без дефектов".
        prefix = text[max(0, match.start() - 45):match.start()]
        if not _NEGATION.search(prefix):
            return True
    return False


def _ratio(count: int, total: int) -> float | None:
    return count / total if total else None


def _semantic_matches(texts, embeddings):
    """Return three boolean arrays, or None when semantic matching is unavailable."""
    if embeddings is None or not texts:
        return None
    limit = embeddings.settings.semantic.limits.max_reviews
    if len(texts) > limit or limit < 1:
        return None  # Do not silently classify only a subset.
    try:
        import numpy as np

        anchors = [phrase for positive, negative in _TOPICS for phrase in (*positive, *negative)]
        # Respect the configured embedding service batch limit even for prototypes.
        prototypes = np.concatenate([embeddings.vectors(anchors[i:i + limit])
                                     for i in range(0, len(anchors), limit)])
        similarities = embeddings.vectors(texts) @ prototypes.T
        matches = []
        offset = 0
        for positive, negative in _TOPICS:
            middle = offset + len(positive)
            end = middle + len(negative)
            similarity = similarities[:, offset:middle].max(axis=1)
            contrary = similarities[:, middle:end].max(axis=1)
            matches.append((similarity >= _SEMANTIC_MIN) & (similarity - contrary >= _SEMANTIC_MARGIN))
            offset = end
        embeddings.checkpoint()
        return matches
    except (ImportError, OSError, ValueError):
        # Model availability/validation failure is not a reason to lose textual data.
        # Cooperative cancellation is a RuntimeError and is deliberately not caught.
        return None


def analyze_content(title: str, revisions, *, embeddings=None, evidence=None) -> ContentMetrics:
    texts = []
    original_texts = []
    text_reviews = []
    blank_reviews = []
    total = 0
    for revision in revisions:
        total += 1
        value = revision.text_normalized or revision.text_original or ''
        text = _normalize(value)
        if text:
            texts.append(text)
            original_texts.append(value.strip())
            text_reviews.append(revision)
        else:
            blank_reviews.append(revision)
    count = len(texts)
    clothing = bool(_CLOTHING.search(_normalize(title)))
    semantic = _semantic_matches(original_texts, embeddings)
    fit = 0
    issues = 0
    positive = 0
    fit_rows, issue_rows, positive_rows = [], [], []
    for i, text in enumerate(texts):
        fit_rule = clothing and _mentions(_FIT, text)
        issue_rule = _mentions(_ISSUE, text)
        positive_rule = _mentions(_POSITIVE, text)
        fit_match = bool(fit_rule or (clothing and semantic is not None and semantic[0][i]
                                    and not _FIT_OK.search(text) and not _FIT.search(text)))
        issue_match = bool(issue_rule or (semantic is not None and semantic[1][i]
                                         and not positive_rule and not _QUALITY_OK.search(text)
                                         and not _ISSUE.search(text)))
        positive_match = bool(positive_rule or (semantic is not None and semantic[2][i]
                                               and not issue_rule and not _POSITIVE.search(text)))
        fit += fit_match
        issues += issue_match
        positive += positive_match
        if fit_match:
            fit_rows.append(text_reviews[i])
        if issue_match:
            issue_rows.append(text_reviews[i])
        if positive_match:
            positive_rows.append(text_reviews[i])
    if evidence is not None:
        if total:
            evidence[-1, 'no_text_ratio'] = tuple(blank_reviews)
        if count:
            if clothing:
                evidence[-1, 'size_mismatch_ratio'] = tuple(fit_rows)
            evidence[-1, 'quality_issue_ratio'] = tuple(issue_rows)
            evidence[-1, 'quality_positive_ratio'] = tuple(positive_rows)
    return ContentMetrics(total, count, _ratio(total - count, total),
                          _ratio(fit, count) if clothing else None,
                          _ratio(issues, count), _ratio(positive, count),
                          'rules_and_embeddings' if semantic is not None else 'rules')
