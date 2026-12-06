"""Tests for review content ratios, including missing and zero values."""

from types import SimpleNamespace

from reviewlens.ui.content_metrics import analyze_content


def review(text):
    return SimpleNamespace(text_normalized=text, text_original=text)


def test_content_ratios_use_correct_denominators():
    data = [review('Маломерят, швы разошлись.'), review('Отличное качество, без брака.'),
            review('Не маломерит. Нет дефектов.'), review('  '), review(None)]
    result = analyze_content('Джинсы мужские', data)
    assert result.total == 5
    assert result.with_text == 3
    assert result.no_text_ratio == 2 / 5
    assert result.size_mismatch_ratio == 1 / 3
    assert result.quality_issue_ratio == 1 / 3
    assert result.quality_positive_ratio == 1 / 3


def test_missing_not_zero():
    result = analyze_content('Футболка', [])
    assert result.no_text_ratio is None
    assert result.size_mismatch_ratio is None
    result = analyze_content('Телефон', [review('Хороший товар')])
    assert result.size_mismatch_ratio is None
    assert result.quality_issue_ratio == 0
    assert result.no_text_ratio == 0
    result = analyze_content('Футболка', [review(None)])
    assert result.no_text_ratio == 1
    assert result.size_mismatch_ratio is None
    assert result.quality_issue_ratio is None


def test_explicit_mixed_quality_feedback_counts_both():
    result = analyze_content('Платье', [review('Хорошее качество ткани, но торчат нитки. На размер меньше.')])
    assert result.quality_positive_ratio == 1
    assert result.quality_issue_ratio == 1
    assert result.size_mismatch_ratio == 1


def test_semantic_expansion_and_contrary_margin():
    import pytest

    from reviewlens.ui.content_metrics import _TOPICS

    np = pytest.importorskip("numpy")

    class Encoder:
        settings = SimpleNamespace(semantic=SimpleNamespace(limits=SimpleNamespace(max_reviews=50)))

        @staticmethod
        def checkpoint():
            pass

        @staticmethod
        def vectors(texts):
            lookup = {phrase: np.eye(6)[2 * index + side]
                      for index, pair in enumerate(_TOPICS)
                      for side, phrases in enumerate(pair) for phrase in phrases}
            lookup['Вещь явно села не как ожидалось'] = np.eye(6)[0]
            lookup['Все подошло'] = np.eye(6)[1]
            lookup['Не маломерит'] = np.eye(6)[0]
            return np.stack([lookup[text] for text in texts])

    result = analyze_content('Джинсы', [review('Вещь явно села не как ожидалось'),
                                        review('Все подошло'), review('Не маломерит')], embeddings=Encoder())
    assert result.method == 'rules_and_embeddings'
    assert result.size_mismatch_ratio == 1 / 3
