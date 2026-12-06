"""Regression tests for metric evidence, badges, and display."""

from types import SimpleNamespace

from reviewlens.ui.card_assessment import assessment
from reviewlens.ui.content_metrics import analyze_content
from reviewlens.ui.product_header import display_sku, product_link
from reviewlens.ui.visuals import metric_assessment


def test_exact_content_membership():
    blank = SimpleNamespace(text_normalized='', text_original=' ')
    fit = SimpleNamespace(text_normalized='Маломерит', text_original='Маломерит')
    bad = SimpleNamespace(text_normalized='Швы разошлись', text_original='Швы разошлись')
    evidence = {}
    result = analyze_content('Джинсы', [blank, fit, bad], evidence=evidence)
    assert result.no_text_ratio == 1 / 3
    assert evidence[-1, 'no_text_ratio'] == (blank,)
    assert evidence[-1, 'size_mismatch_ratio'] == (fit,)
    assert evidence[-1, 'quality_issue_ratio'] == (bad,)
    assert evidence[-1, 'quality_positive_ratio'] == ()


def test_assessment_is_multi_signal():
    group = SimpleNamespace(sample_size=100, score=10, features={'exact_duplicate_ratio': SimpleNamespace(value=.05)})
    card = SimpleNamespace(result=SimpleNamespace(score=10, groups=(group,), unknown_reviews=0),
                           content_metrics=SimpleNamespace(no_text_ratio=.1))
    assert assessment(card)[0] == '✓ Высокая оригинальность'
    card.content_metrics.no_text_ratio = .8
    assert assessment(card)[0] == '! Подозрительно'
    card.result.score = 80
    group.features['exact_duplicate_ratio'].value = .5
    assert assessment(card)[0] == '✕ Не прошел проверку'
    card.result.score = None
    assert assessment(card)[0] == '! Подозрительно'


def test_sku_and_zero():
    card = SimpleNamespace(result=SimpleNamespace(external_card_id='dom:pool:wb:12345'))
    assert display_sku(card) == '12345'
    assert product_link('wb', '12345') == 'https://www.wildberries.ru/catalog/12345/detail.aspx'
    assert not product_link('wb', '12345/<script>')
    assert metric_assessment('Точные дубликаты', 0, 'exact_duplicate_ratio') == ('Отсутствует', '#16A34A')
    assert metric_assessment('Фото', None, 'photo_ratio')[0] == 'Недостаточно данных'


def test_statistical_member_counts():
    from datetime import UTC, datetime

    from reviewlens.analysis.statistical import extract_features

    near = SimpleNamespace(min_informative_tokens=2, character_ngram=2, simhash_bits=32,
                           max_hamming_distance=2, jaccard_threshold=.8, min_cluster_size=2)
    cfg = SimpleNamespace(near_duplicates=near, short_text_max_tokens=2,
                          timezone='UTC', min_temporal_days=1, zero_mad_min_absolute_deviation=2)
    def row(text, rating, photo, author, day):
        return SimpleNamespace(text_lexical=text, rating=rating, has_photo=photo, author_key=author,
                               published_at=datetime(2026, 1, day, tzinfo=UTC))
    rows = (row('exact text', 5, True, 'a', 1), row('exact text', 4, False, 'a', 5),
            row('other wording here', 5, None, 'b', 5), row('', 3, False, None, 10))
    members = {}
    result = extract_features(rows, cfg, exhausted=True, burst_threshold=1, members=members)
    assert members['exact_duplicate_ratio'] == rows[:2]
    assert members['five_star_ratio'] == (rows[0], rows[2])
    assert members['photo_ratio'] == (rows[0],)
    assert members['repeat_author_ratio'] == rows[:2]
    assert members['short_review_ratio'] == rows[:2]
    assert members['burst_ratio'] == (rows[1], rows[2])
    for key, matching in members.items():
        assert len(matching) == result[key].numerator


def test_semantic_members_match_cluster_count():
    import numpy as np

    from reviewlens.analysis.semantic.clustering import semantic_features

    class Encoder:
        settings = SimpleNamespace(semantic=SimpleNamespace(
            limits=SimpleNamespace(min_informative_tokens=1, max_reviews=10),
            clustering=SimpleNamespace(min_cluster_size=2, similarity_threshold=.9)))

        @staticmethod
        def checkpoint():
            pass

        @staticmethod
        def vectors(texts):
            return np.array([[1., 0.] if text == 'same' else [0., 1.] for text in texts])

    rows = tuple(SimpleNamespace(text_normalized=text, text_lexical=text) for text in ('same', 'other', 'same'))
    members = {}
    result = semantic_features(rows, Encoder(), members=members)
    assert result['semantic_cluster_ratio'].numerator == 2
    assert members['semantic_cluster_ratio'] == (rows[0], rows[2])
