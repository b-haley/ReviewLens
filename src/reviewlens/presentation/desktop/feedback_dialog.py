"""Collect a user correction and save it outside the Qt UI thread."""

import asyncio
import sys
from math import ceil
from uuid import uuid4

from PySide6.QtCore import Qt, QThread, QTimer, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import DBAPIError

from reviewlens.analysis.review_feedback import (
    ABSA_METRICS,
    LABEL_SECTIONS,
    ReviewFeedback,
)
from reviewlens.presentation.desktop.review_dialog import (
    marketplace_accent,
    plain,
    review_browser,
    review_text,
)
from reviewlens.storage.review_feedback import save_review_feedback

THANKS = "Спасибо, Ваше улучшение будет учтено в следующей версии ReviewLens"
_SHORT_CAPTIONS = {"neutral": "Без оценки", "fits": "В размер", "mixed": "Смешанная"}


def _uncheck_other_choices(buttons, selected):
    if selected.isChecked():
        for button in buttons.buttons():
            if button is not selected:
                button.setChecked(False)


def show_thanks(parent):
    owner = parent
    while owner is not None and owner.parentWidget() is not None:
        owner = owner.parentWidget()
    toast = QLabel(THANKS, owner, Qt.WindowType.ToolTip)
    toast.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    toast.setStyleSheet("background: #31213c; color: white; border-radius: 10px; padding: 14px 20px;")
    toast.adjustSize()
    screen = (parent or toast).screen().availableGeometry()
    toast.move(screen.center().x() - toast.width() // 2, screen.top() + 20)
    toast.show()
    QTimer.singleShot(7000, toast.deleteLater)


class FeedbackWorker(QThread):
    def __init__(self, root, feedback, parent):
        super().__init__(parent)
        self.root, self.feedback = root, feedback
        self.error = ""

    def run(self):
        try:
            loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
            asyncio.run(save_review_feedback(self.root, self.feedback), loop_factory=loop_factory)
        except DBAPIError as exc:
            self.error = ("Обновите схему базы данных, чтобы сохранять исправления."
                          if getattr(exc.orig, "sqlstate", None) == "42P01"
                          else "База данных недоступна. Исправление пока не сохранено.")
        except Exception:  # noqa: BLE001
            self.error = "Не удалось сохранить исправление. Проверьте подключение к базе данных."


class FeedbackDialog(QDialog):
    def __init__(self, parent, root, review, product_sku, version, metric, prediction, *, review_number=1):
        super().__init__(parent)
        self.root, self.review, self.product_sku = root, review, product_sku
        self.version, self.metric_key, self.prediction = version, metric, prediction
        self.submission_id = uuid4()
        self.worker = None
        self.sections = {}
        self.setWindowTitle("Уточнить оценку отзыва")
        layout = QVBoxLayout(self)
        self.form = QScrollArea(self)
        self.form.setFrameShape(QFrame.Shape.NoFrame)
        self.form.setWidgetResizable(True)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.addWidget(plain(f"Не соответствует разделу «{ABSA_METRICS[metric][0]}»"))
        self.preview = review_browser(body, [(review, review_text(review))], 'wb', start_index=review_number)
        self.preview.setObjectName("feedbackReviewPreview")
        self.preview.setFrameShape(QFrame.Shape.NoFrame)
        self.preview.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview.document().documentLayout().documentSizeChanged.connect(self._resize_preview)
        body_layout.addWidget(self.preview)
        body_layout.addWidget(plain("Выберите подходящие оценки. Пустой раздел будет записан как «не упоминается» или «нет» для негатива."))
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        accent = marketplace_accent('wb')
        body.setStyleSheet(f"""
            QPushButton[feedbackChoice="true"] {{
                background: white; color: #172033; border: 1px solid #cbd5e1;
                border-radius: 16px; padding: 0 7px; font-size: 12px;
            }}
            QPushButton[feedbackChoice="true"]:checked {{ background: {accent}; color: white; border-color: {accent}; }}
            QPushButton[feedbackChoice="true"]:hover, QPushButton[feedbackChoice="true"]:focus {{ border-color: {accent}; }}
        """)
        for i, (head, (title, choices)) in enumerate(LABEL_SECTIONS.items()):
            section = QGroupBox(title)
            choices_layout = QVBoxLayout(section)
            group = QButtonGroup(section)
            group.setExclusive(False)
            group.buttonClicked.connect(lambda button, group=group: _uncheck_other_choices(group, button))
            values = [value for value in choices if value != "not_mentioned"]
            columns = 2 if len(values) <= 4 else 3
            for index, value in enumerate(values):
                if index % columns == 0:
                    row = QHBoxLayout()
                    choices_layout.addLayout(row)
                caption = "Не подошёл" if head == "size" and value == "mixed" else _SHORT_CAPTIONS.get(value, choices[value])
                button = QPushButton(caption)
                if caption != choices[value]:
                    button.setToolTip(choices[value])
                button.setProperty("feedbackChoice", True)
                button.setCheckable(True)
                button.setFixedHeight(32)
                group.addButton(button, index)
                row.addWidget(button)
                if index % columns == columns - 1 or index == len(values) - 1:
                    row.addStretch()
            choices_layout.addStretch()
            self.sections[head] = group, values
            grid.addWidget(section, i // 2, i % 2)
        body_layout.addLayout(grid)
        self.form.setWidget(body)
        layout.addWidget(self.form, 1)
        self.buttons = QDialogButtonBox()
        self.buttons.addButton("Отменить", QDialogButtonBox.ButtonRole.RejectRole)
        self.submit = self.buttons.addButton("Отправить", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.send)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._fit_window(body)

    def _resize_preview(self, size):
        height = ceil(size.height()) + 4
        if self.preview.height() != height:
            self.preview.setFixedHeight(height)

    def _fit_window(self, body):
        screen = (self.parentWidget() or self).screen().availableGeometry()
        width_limit, height_limit = screen.width() - 24, screen.height() - 48
        margin = self.layout().contentsMargins()
        horizontal = margin.left() + margin.right()
        vertical = margin.top() + margin.bottom() + self.buttons.sizeHint().height() + self.layout().spacing()
        width = min(width_limit, max(900, body.minimumSizeHint().width() + horizontal + 8))
        while True:
            document = self.preview.document()
            document.setTextWidth(width - horizontal - 8)
            self._resize_preview(document.size())
            body.layout().invalidate()
            height = body.layout().heightForWidth(width - horizontal)
            if height < 0:
                height = body.layout().sizeHint().height()
            height += vertical + 16
            if height <= height_limit or width == width_limit:
                self.resize(width, min(height, height_limit))
                return
            width = min(width_limit, width + 140)

    def selected_labels(self):
        labels = {}
        for head, (group, values) in self.sections.items():
            selected = group.checkedId()
            default = False if head == "contains_negative" else "not_mentioned"
            labels[head] = values[selected] if selected >= 0 else default
        return labels

    @Slot()
    def send(self):
        if self.worker is not None:
            return
        feedback = ReviewFeedback(
            self.submission_id, self.review.id, self.product_sku, review_text(self.review),
            self.version, self.metric_key, self.prediction, self.selected_labels(),
        )
        self.worker = FeedbackWorker(self.root, feedback, self)
        self.form.setEnabled(False)
        self.buttons.setEnabled(False)
        self.submit.setText("Сохранение…")
        self.worker.finished.connect(self.saved)
        self.worker.start()

    @Slot()
    def saved(self):
        worker, self.worker = self.worker, None
        self.form.setEnabled(True)
        self.buttons.setEnabled(True)
        self.submit.setText("Отправить")
        error = worker.error
        worker.deleteLater()
        if error:
            QMessageBox.warning(self, "ReviewLens", error)
            return
        parent = self.parentWidget()
        self.accept()
        show_thanks(parent)

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, event):
        if self.worker is None:
            super().closeEvent(event)
        else:
            event.ignore()
