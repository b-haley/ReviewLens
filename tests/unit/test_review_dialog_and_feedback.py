"""Metric evidence stays exact while blank review cards are omitted."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from reviewlens.analysis.absa import Prediction
from reviewlens.ui.feedback_dialog import FeedbackDialog
from reviewlens.ui.review_dialog import review_html, summarize_reviews
from reviewlens.ui.visuals import tile


def test_review_summary_includes_blank_and_unknown_ratings():
    reviews = [SimpleNamespace(text_original=' ', text_normalized='', rating=5),
               SimpleNamespace(text_original='<b>Text</b>', rating=4),
               SimpleNamespace(text_original=None, text_normalized='Fallback', rating=None),
               SimpleNamespace(text_original='  ', text_normalized='   ', rating=1)]
    blank, counts, rows = summarize_reviews(reviews)
    assert blank == 2
    assert [counts[i] for i in range(5, 0, -1)] == [1, 1, 0, 0, 1]
    assert counts[None] == 1
    assert len(rows) == 2
    html = review_html(rows, '#005bff', '#111111', '#ffffff', '#555555')
    assert '&lt;b&gt;Text&lt;/b&gt;' in html
    assert 'Fallback' in html
    assert '<b>Text</b>' not in html
    assert html.count('<table') == 2
    with_feedback = review_html(rows, '#005bff', '#111111', '#ffffff', '#555555', feedback_rows={2})
    assert 'href="review-feedback:2"' in with_feedback and 'href="review-feedback:1"' not in with_feedback
    assert 'align="right" valign="top"' in with_feedback and 'review-action-pill.png' in with_feedback


def test_metric_buttons(monkeypatch):
    from PySide6.QtWidgets import QApplication, QPushButton

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    zero = tile('Точные дубликаты', 0, '', kind='bar', metric='exact_duplicate_ratio', counts=(0, 10), reviews=())
    assert not zero.findChild(QPushButton, 'metricReviews').isEnabled()
    missing = tile('Точные дубликаты', None, '', kind='bar', metric='exact_duplicate_ratio', reviews=None)
    assert not missing.findChild(QPushButton, 'metricReviews').isEnabled()
    nonzero = tile('Точные дубликаты', 20, '', kind='bar', metric='exact_duplicate_ratio', counts=(1, 5), reviews=(object(),))
    assert nonzero.findChild(QPushButton, 'metricReviews').isEnabled()
    blank = tile('Отзывы без текста', 20, '', kind='bar', metric='no_text_ratio', counts=(1, 5), reviews=(object(),))
    assert blank.findChild(QPushButton, 'metricReviews') is None
    for name in ('Индекс оригинальности', 'Выраженность аномалий', 'Индекс оригинальности модели'):
        summary = tile(name, 70, '', kind='ring')
        assert summary.findChild(QPushButton, 'metricReviews') is None


def test_feedback_form_records_empty_sections_and_closes_on_success(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    persist = AsyncMock()
    thanks = Mock()
    monkeypatch.setattr("reviewlens.ui.feedback_dialog.save_review_feedback", persist)
    monkeypatch.setattr("reviewlens.ui.feedback_dialog.show_thanks", thanks)
    review = SimpleNamespace(id=uuid4(), text_original="Коробка порвана. example@example.ru")
    prediction = Prediction({"delivery": "negative"}, frozenset({"size"}), False)
    dialog = FeedbackDialog(None, tmp_path, review, 42, "wb-absa-v4", "delivery_issue_ratio", prediction,
                            review_number=12)
    dialog.show()
    app.processEvents()
    assert "Отзыв 12" in dialog.preview.toPlainText()
    assert review.text_original in dialog.preview.toPlainText()
    assert any(button.text() == "Отменить" for button in dialog.buttons.buttons())
    defaults = {
        "quality": "not_mentioned", "size": "not_mentioned", "completeness": "not_mentioned",
        "delivery": "not_mentioned", "packaging": "not_mentioned", "contains_negative": False,
    }
    assert dialog.selected_labels() == defaults
    group, values = dialog.sections["packaging"]
    assert "not_mentioned" not in values
    positive = group.button(values.index("positive"))
    negative = group.button(values.index("negative"))
    positive.click()
    negative.click()
    assert negative.isChecked() and not positive.isChecked()
    negative.click()
    assert dialog.selected_labels() == defaults
    negative.click()
    def check_closed(*_):
        assert not dialog.isVisible()

    thanks.side_effect = check_closed
    dialog.submit.click()
    assert dialog.worker.wait(5000)
    app.processEvents()
    persist.assert_awaited_once()
    root, feedback = persist.await_args.args
    assert root == tmp_path
    assert feedback.labels == (defaults | {"packaging": "negative"})
    assert feedback.rejected_metric == "delivery_issue_ratio"
    assert feedback.prediction == prediction
    assert "example@example.ru" not in feedback.text_for_storage
    thanks.assert_called_once_with(None)
