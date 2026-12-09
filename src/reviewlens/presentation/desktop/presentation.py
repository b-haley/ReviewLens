"""Desktop controls and user-facing report actions."""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from reviewlens.presentation.desktop.visuals import StatisticsPanel


def show_full_statistics(parent):
    row = parent.card_picker.currentIndex()
    result = parent.result
    if result is None or not 0 <= row < len(result.cards):
        QMessageBox.information(parent, 'ReviewLens', 'Сначала выберите карточку товара.')
        return
    dialog = QDialog(parent)
    dialog.setWindowTitle('ReviewLens — статистика')
    layout = QVBoxLayout(dialog)
    close = QPushButton('Вернуться к основному окну (Esc)')
    close.clicked.connect(dialog.reject)
    layout.addWidget(close)
    panel = StatisticsPanel(parent.analytics.feature_names, extra_fields=parent.analytics.extra_fields,
                            feedback_root=parent.analytics.feedback_root, submitted_ids=parent.analytics.submitted_ids)
    panel.show_card(result.cards[row], result)
    layout.addWidget(panel, 1)
    dialog.showFullScreen()
    dialog.exec()


def open_report(parent, path):
    if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
        QMessageBox.warning(parent, 'ReviewLens', f'Не удалось открыть файл:\n{path}')


def show_report_actions(parent, destination):
    dialog = QDialog(parent)
    dialog.setWindowTitle('Отчёт сохранён')
    layout = QVBoxLayout(dialog)
    label = QLabel(f'Отчёт сохранён:\n{destination}')
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    layout.addWidget(label)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(dialog.accept)
    for caption, filename in (('Открыть HTML', 'report.html'), ('Открыть CSV', 'report.csv'), ('Открыть Excel', 'report.xlsx')):
        path = Path(destination) / filename
        button = buttons.addButton(caption, QDialogButtonBox.ButtonRole.ActionRole)
        button.setEnabled(path.is_file())
        button.clicked.connect(lambda checked=False, file=path: open_report(dialog, file))
    layout.addWidget(buttons)
    dialog.exec()
