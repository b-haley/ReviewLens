"""Desktop entry point: python -m reviewlens.ui.app."""

import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

import yaml
from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace, RunStatus
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.orchestration.scheduler import (
    TERMINAL,
    CancellationToken,
    Task,
    TaskQueue,
)
from reviewlens.reporting.exporter import export_report
from reviewlens.ui.service import (
    AnalysisRequest,
    CardView,
    DesktopResult,
    analyze_request,
)


class ReportWorker(QThread):
    def __init__(self, root: Path, task: Task, parent: QWidget) -> None:
        super().__init__(parent)
        self.root = root
        self.task = task
        self.destination: Path | None = None
        self.error = ""

    def run(self) -> None:
        try:
            self.destination = export_report(self.root, self.task)
        except Exception as exc:  # noqa: BLE001 -- worker boundary
            self.error = type(exc).__name__


class AnalysisWorker(QThread):
    progress = Signal(str)

    def __init__(self, root: Path, task: Task, token: CancellationToken, parent: QWidget) -> None:
        super().__init__(parent)
        self.root = root
        self.task = task
        self.token = token
        self.result: DesktopResult | None = None
        self.error = ""

    def report(self, message: str) -> None:
        self.token.checkpoint()
        self.progress.emit(message)

    def run(self) -> None:
        try:
            self.token.checkpoint()
            self.result = asyncio.run(analyze_request(
                self.root, self.task.request, self.report, settings=self.task.settings,
            ))
            self.token.checkpoint()
        except Exception as exc:  # noqa: BLE001 -- worker boundary; never display secrets
            self.result = None
            self.error = type(exc).__name__


STATUS = {
    RunStatus.PENDING: "В очереди",
    RunStatus.RUNNING: "Выполняется",
    RunStatus.CANCELLING: "Отмена…",
    RunStatus.CANCELLED: "Отменена",
    RunStatus.COMPLETED: "Готово",
    RunStatus.FAILED: "Ошибка",
}


def load_capacity(root: Path) -> int:
    try:
        data = yaml.safe_load((root / "config/orchestration.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError("Invalid orchestration config") from exc
    if not isinstance(data, dict):
        raise ConfigurationError("Invalid orchestration config")
    capacity = data.get("max_session_tasks")
    if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
        raise ConfigurationError("Invalid queue capacity")
    return capacity


def score_text(score: float | None) -> str:
    return "Недостаточно данных" if score is None else f"{score:.2f} / 100"


FEATURE_NAMES = {
    "exact_duplicate_ratio": "Точные дубликаты",
    "near_duplicate_ratio": "Похожие тексты",
    "semantic_cluster_ratio": "Семантически похожие отзывы",
    "semantic_cluster_count": "Количество семантических кластеров",
    "short_review_ratio": "Короткие отзывы",
    "five_star_ratio": "Оценки 5★",
    "photo_ratio": "Отзывы с фото",
    "repeat_author_ratio": "Повторяющиеся авторы",
    "burst_strength": "Сила временного всплеска",
    "burst_ratio": "Отзывы во всплеске",
    "duplicate_burst_ratio": "Дубликаты во всплеске",
}
REASONS = {
    "insufficient_reviews": "Мало отзывов",
    "insufficient_feature_coverage": "Недостаточно признаков",
    "insufficient_independent_features": "Мало независимых групп признаков",
    "insufficient_confidence": "Недостаточная достоверность данных",
}


def card_details(card: CardView) -> str:
    lines = [card.title, card.result.external_card_id,
             f"Score карточки (максимум по моделям): {score_text(card.result.score)}",
             (f"Отзывов: {card.reviews}; вариантов: {card.variants}; "
              f"без определённой модели: {card.result.unknown_reviews}"),
             f"Пул исчерпан: {'да' if card.exhausted else 'нет'}"]
    for group in card.result.groups:
        lines.extend(["", "Модель: " + " / ".join(part for part in group.model if part),
                      f"Выборка: {group.sample_size}; Score: {score_text(group.score)}",
                      f"Confidence: {group.confidence:.1%}; покрытие: {group.coverage:.1%}"])
        if group.reason:
            lines.append(REASONS.get(group.reason, group.reason))
        for key, feature in group.features.items():
            if feature.value is None:
                value = "нет данных"
            elif key.endswith("_ratio"):
                value = f"{feature.value:.1%}"
            else:
                value = f"{feature.value:.2f}"
            lines.append(f"  {FEATURE_NAMES.get(key, key)}: {value}")
    return "\n".join(lines)


class MainWindow(QMainWindow):
    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        settings = load_settings(root)
        limits = settings.collection.limits
        self.worker: AnalysisWorker | None = None
        self.report_worker: ReportWorker | None = None
        self.result: DesktopResult | None = None
        self.queue = TaskQueue(load_capacity(root))
        self.selected_id: UUID | None = None
        self.setWindowTitle("ReviewLens — анализ отзывов")
        self.resize(1120, 780)
        self.setMinimumSize(780, 560)
        central = QWidget()
        layout = QVBoxLayout(central)
        title = QLabel("ReviewLens")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        notice = QLabel("СИНТЕТИЧЕСКИЙ РЕЖИМ · Без запросов к маркетплейсам · Без записи в БД")
        notice.setWordWrap(True)
        semantic = QLabel("Семантический анализ: включён" if settings.semantic.enabled
                          else "Семантический анализ: выключен (config/models.yaml)")
        semantic.setWordWrap(True)
        notice.setStyleSheet("font-weight: bold;")
        layout.addWidget(notice)
        layout.addWidget(semantic)
        form = QFormLayout()
        self.market = QComboBox()
        self.market.addItem("Wildberries", Marketplace.WB.value)
        self.market.addItem("Ozon", Marketplace.OZON.value)
        self.mode = QComboBox()
        self.mode.addItem("Поисковый запрос", False)
        self.mode.addItem("URL товара (тестовый SKU)", True)
        self.query = QLineEdit("headphones")
        self.cards = QSpinBox()
        self.cards.setRange(1, limits.max_cards)
        self.cards.setValue(limits.default_cards)
        self.reviews = QSpinBox()
        self.reviews.setRange(1, limits.max_reviews)
        self.reviews.setValue(limits.default_reviews)
        form.addRow("Маркетплейс", self.market)
        form.addRow("Тип ввода", self.mode)
        form.addRow("Запрос / URL", self.query)
        form.addRow("Лимит карточек", self.cards)
        form.addRow("Лимит отзывов на карточку", self.reviews)
        layout.addLayout(form)
        actions = QHBoxLayout()
        self.start_button = QPushButton("Добавить анализ в очередь")
        self.demo_button = QPushButton("Демо аномалий WB (60 отзывов)")
        self.demo_button.setEnabled(limits.max_reviews >= 60)
        self.demo_available = limits.max_reviews >= 60
        actions.addWidget(self.start_button)
        actions.addWidget(self.demo_button)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addWidget(QLabel("Задачи текущего сеанса"))
        self.task_list = QListWidget()
        self.task_list.setMaximumHeight(150)
        layout.addWidget(self.task_list)
        queue_actions = QHBoxLayout()
        self.cancel_button = QPushButton("Отменить выбранную")
        self.retry_button = QPushButton("Повторить выбранную")
        self.clear_button = QPushButton("Очистить завершённые")
        self.export_button = QPushButton("Экспорт HTML / CSV / JSON")
        for control in (self.cancel_button, self.retry_button, self.clear_button, self.export_button):
            queue_actions.addWidget(control)
        layout.addLayout(queue_actions)
        self.status = QLabel("Готово к запуску")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        splitter = QSplitter()
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Карточка", "Отзывы", "Модели", "Не определены", "Score"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Выберите карточку, чтобы увидеть статистику по моделям.")
        splitter.addWidget(self.table)
        splitter.addWidget(self.details)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        footer = QLabel("Score отражает выраженность паттернов, а не вероятность накрутки. "
                        "Confidence — достаточность данных.")
        footer.setWordWrap(True)
        layout.addWidget(footer)
        self.setCentralWidget(central)
        self.start_button.clicked.connect(self.start)
        self.demo_button.clicked.connect(self.start_showcase)
        self.market.currentIndexChanged.connect(self.update_hint)
        self.mode.currentIndexChanged.connect(self.update_hint)
        self.table.itemSelectionChanged.connect(self.show_details)
        self.task_list.currentRowChanged.connect(self.select_task)
        self.cancel_button.clicked.connect(self.cancel_selected)
        self.retry_button.clicked.connect(self.retry_selected)
        self.clear_button.clicked.connect(self.clear_finished)
        self.export_button.clicked.connect(self.export_selected)
        self.refresh_queue()

    @Slot()
    def update_hint(self) -> None:
        wb = self.market.currentData() == Marketplace.WB.value
        if self.mode.currentData():
            self.query.setText("https://www.wildberries.ru/catalog/910002/detail.aspx" if wb
                               else "https://www.ozon.ru/product/demo-speaker-930002/")
        else:
            self.query.setText("headphones" if wb else "speakers")

    def refresh_queue(self) -> None:
        tasks = self.queue.tasks
        self.task_list.blockSignals(True)
        try:
            self.task_list.clear()
            selected_row = -1
            for row, task in enumerate(tasks):
                request = task.request
                status = STATUS[task.run.status]
                self.task_list.addItem(
                    f"{status} · {request.marketplace.value.upper()} · попытка {task.run.attempt_number}"
                    f" · {request.value} · {str(task.run.id)[:8]}",
                )
                if task.run.id == self.selected_id:
                    selected_row = row
            self.task_list.setCurrentRow(selected_row)
        finally:
            self.task_list.blockSignals(False)
        self.select_task(selected_row)
        has_space = len(tasks) < self.queue.capacity
        self.start_button.setEnabled(has_space)
        self.demo_button.setEnabled(has_space and self.demo_available)
        self.clear_button.setEnabled(any(t.run.status in TERMINAL for t in tasks))

    @Slot(int)
    def select_task(self, row: int) -> None:
        tasks = self.queue.tasks
        task = tasks[row] if 0 <= row < len(tasks) else None
        self.selected_id = task.run.id if task else None
        status = task.run.status if task else None
        self.cancel_button.setEnabled(status in (RunStatus.PENDING, RunStatus.RUNNING))
        self.export_button.setEnabled(
            status == RunStatus.COMPLETED and task is not None and task.result is not None
            and self.report_worker is None,
        )
        self.retry_button.setEnabled(status in TERMINAL and len(tasks) < self.queue.capacity)
        self.result = None
        self.table.setRowCount(0)
        self.details.clear()
        if task is not None and task.result is not None:
            self.show_result(task.result)
        elif task is not None and task.message:
            self.details.setPlainText(f"Ошибка анализа: {task.message}")

    @Slot()
    def export_selected(self) -> None:
        if self.selected_id is None or self.report_worker is not None:
            return
        task = self.queue.get(self.selected_id)
        if task.run.status != RunStatus.COMPLETED or task.result is None:
            return
        self.report_worker = ReportWorker(self.root, task, self)
        self.export_button.setEnabled(False)
        self.report_worker.finished.connect(self.report_finished)
        self.report_worker.start()

    @Slot()
    def report_finished(self) -> None:
        worker = self.report_worker
        if worker is None:
            return
        self.report_worker = None
        destination, error = worker.destination, worker.error
        worker.deleteLater()
        self.refresh_queue()
        if destination is not None:
            QMessageBox.information(self, "ReviewLens", f"Отчёт сохранён:\n{destination}")
        else:
            QMessageBox.warning(self, "ReviewLens", f"Ошибка экспорта: {error}")

    @Slot()
    def cancel_selected(self) -> None:
        if self.selected_id is not None:
            self.queue.cancel(self.selected_id)
            if self.selected_id == self.queue.active_id:
                self.status.setText("Отмена: ожидание ближайшей контрольной точки…")
            self.refresh_queue()

    @Slot()
    def retry_selected(self) -> None:
        if self.selected_id is not None:
            try:
                task = self.queue.retry(self.selected_id)
            except ValueError:
                self.status.setText("Повтор недоступен: очередь заполнена или задача ещё выполняется")
                return
            self.selected_id = task.run.id
            self.refresh_queue()
            self.start_next()

    @Slot()
    def clear_finished(self) -> None:
        self.queue.clear_finished()
        self.refresh_queue()

    @Slot()
    def start(self) -> None:
        self.launch(False)

    @Slot()
    def start_showcase(self) -> None:
        if not self.demo_available:
            return
        self.market.setCurrentIndex(0)
        self.mode.setCurrentIndex(0)
        self.query.setText("headphones")
        self.cards.setValue(1)
        self.reviews.setValue(max(60, self.reviews.value()))
        self.launch(True)

    def launch(self, showcase: bool) -> None:
        value = self.query.text().strip()
        if not value:
            self.status.setText("Введите поисковый запрос или URL")
            return
        request = AnalysisRequest(Marketplace(self.market.currentData()), value,
                                  bool(self.mode.currentData()), self.cards.value(),
                                  self.reviews.value(), showcase)
        try:
            task = self.queue.submit(request, load_settings(self.root))
        except (ConfigurationError, ValueError):
            self.status.setText("Не удалось добавить задачу: проверьте настройки и ёмкость очереди")
            return
        self.selected_id = task.run.id
        self.refresh_queue()
        self.start_next()

    def start_next(self) -> None:
        if self.worker is not None:
            return
        started = self.queue.start_next()
        if started is None:
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            return
        task, token = started
        self.progress.setRange(0, 0)
        self.status.setText("Запуск анализа…")
        self.worker = AnalysisWorker(self.root, task, token, self)
        self.worker.progress.connect(self.show_progress)
        self.worker.finished.connect(self.finished)
        self.refresh_queue()
        self.worker.start()

    @Slot(str)
    def show_progress(self, message: str) -> None:
        if (self.worker is not None
                and self.queue.get(self.worker.task.run.id).run.status == RunStatus.RUNNING):
            self.status.setText(message)

    @Slot(object)
    def show_result(self, result: DesktopResult) -> None:
        self.result = result
        self.table.setRowCount(len(result.cards))
        for row, card in enumerate(result.cards):
            values = (card.title, str(card.reviews), str(len(card.result.groups)),
                      str(card.result.unknown_reviews), score_text(card.result.score))
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        if result.cards:
            self.table.selectRow(0)
        if not result.cards:
            self.details.setPlainText("Карточки в синтетическом каталоге не найдены")

    @Slot()
    def show_details(self) -> None:
        row = self.table.currentRow()
        if self.result is not None and 0 <= row < len(self.result.cards):
            self.details.setPlainText(card_details(self.result.cards[row]))
        else:
            self.details.clear()

    @Slot()
    def finished(self) -> None:
        worker = self.worker
        if worker is None:
            return
        task = self.queue.finish(worker.task.run.id, result=worker.result, error=worker.error)
        self.worker = None
        worker.deleteLater()
        self.status.setText(STATUS[task.run.status])
        self.refresh_queue()
        self.start_next()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.report_worker is not None:
            self.status.setText("Экспорт ещё выполняется…")
            event.ignore()
        elif self.worker is not None:
            self.status.setText("Отмените задачи или дождитесь их окончания перед закрытием")
            event.ignore()
        else:
            event.accept()


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens Desktop (synthetic only)")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--smoke", action="store_true", help="Construct the window and exit")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    try:
        window = MainWindow(args.root.resolve())
    except (ConfigurationError, OSError, ValueError):
        if args.smoke:
            print("GUI CONFIG ERROR")
        else:
            QMessageBox.critical(None, "ReviewLens", "Проверьте конфигурацию и корень проекта.")
        return 1
    if args.smoke:
        window.close()
        print("GUI CONSTRUCTION OK")
        return 0
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
