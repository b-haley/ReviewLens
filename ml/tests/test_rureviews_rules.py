import pytest

from ml.datasets.rureviews_rules import annotate
from ml.datasets.validator import validate_record


@pytest.mark.parametrize(("text", "head", "expected"), [
    ("Вместо чулок через почти месяц получила органайзер.", "delivery", "negative"),
    ("Не положили маленький подарок.", "completeness", "mixed"),
    ("Размер не подошёл, выбрала другую вещь.", "size", "mixed"),
    ("Короткие рукава, размер не подошёл.", "size", "runs_small"),
    ("Дал не тот трек, но товар пришёл.", "delivery", "mixed"),
    ("Просвечивает, хотя пошито аккуратно.", "quality", "negative"),
    ("Доставка месяц. Ровные швы.", "delivery", "neutral"),
    ("Не маломерит, всё отлично.", "size", "fits"),
    ("Прислали другой цвет.", "completeness", "not_mentioned"),
])
def test_reviewed_cues_and_offsets(text, head, expected):
    labels, evidence = annotate(text)
    assert labels[head] == expected
    assert not validate_record({
        "id": "test", "source": "rureviews", "text": text, "labels": labels, "evidence": evidence,
        "metadata": {"schema_version": "1.0", "annotation_method": "weak_rules", "human_verified": False},
    })
