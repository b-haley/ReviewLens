"""Desktop entry point: python -m reviewlens.ui.app."""

import argparse
import asyncio
import sys
from pathlib import Path
from threading import Event
from uuid import UUID

import yaml
from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from reviewlens.analysis.absa import AbsaRuntime
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CacheMode, Marketplace, RunStatus
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.marketplaces.live.contracts import LiveError, Product, parse_input
from reviewlens.marketplaces.live.service import discover_live
from reviewlens.marketplaces.live.transport import http_498_timer, reset_http_498_timer
from reviewlens.orchestration.async_cancel import run_cancellable
from reviewlens.orchestration.scheduler import (
    TERMINAL,
    CancellationToken,
    Cancelled,
    Task,
    TaskQueue,
)
from reviewlens.presentation import FEATURE_NAMES
from reviewlens.reporting.named_export import export_named_report
from reviewlens.ui.controls import ContrastCheckBox, LimitEdit, external_spin_controls
from reviewlens.ui.presentation import show_full_statistics, show_report_actions
from reviewlens.ui.service import (
    AnalysisRequest,
    CardView,
    DesktopResult,
    analyze_request,
)
from reviewlens.ui.variant_picker import VariantPicker, VariantWorker
from reviewlens.ui.visuals import (
    NAMES,
    MarketplacePicker,
    StatisticsPanel,
    StatusLabel,
    clean_text,
    theme_switch,
)

EXTRA_CARD_FIELDS = ()


class ReportWorker(QThread):
    def __init__(self, root: Path, task: Task, parent: QWidget, title: str | None = None, *, dark=False) -> None:
        super().__init__(parent)
        self.root = root
        self.task = task
        self.title = title
        self.dark = dark
        self.destination: Path | None = None
        self.error = ""

    def run(self) -> None:
        try:
            self.destination = export_named_report(self.root, self.task, self.title, dark=self.dark)
        except Exception as exc:  # noqa: BLE001
            self.error = type(exc).__name__


class AnalysisWorker(QThread):
    progress = Signal(str)

    def __init__(self, root: Path, task: Task, token: CancellationToken, parent: QWidget,
                 challenge_budget: list[int], *, absa_runtime=None) -> None:
        super().__init__(parent)
        self.root = root
        self.task = task
        self.token = token
        self.challenge_budget = challenge_budget
        self.absa_runtime = absa_runtime
        self.result: DesktopResult | None = None
        self.error = ""

    def report(self, message: str) -> None:
        self.token.checkpoint()
        self.progress.emit(message)

    def run(self) -> None:
        try:
            self.token.checkpoint()
            self.result = asyncio.run(run_cancellable(analyze_request(
                self.root, self.task.request, self.report, settings=self.task.settings,
                challenge_budget=self.challenge_budget,
                absa_runtime=self.absa_runtime,
            ), self.token))
            self.token.checkpoint()
        except LiveError as exc:
            self.result = None
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.result = None
            self.error = type(exc).__name__


class DiscoveryWorker(QThread):
    progress = Signal(str)

    def __init__(self, root, market, value, limit, settings, parent, source_mode=None):
        super().__init__(parent)
        self.root, self.market, self.value, self.limit = root, market, value, limit
        self.source_mode = source_mode
        self.settings = settings
        self.token = CancellationToken()
        self.products: tuple[Product, ...] = ()
        self.error = ""

    def report(self, message):
        self.token.checkpoint()
        self.progress.emit(message)

    def run(self):
        try:
            self.products = asyncio.run(run_cancellable(discover_live(self.root, self.market, self.value,
                                                      self.limit, self.settings, self.report,
                                                      source_mode=self.source_mode), self.token))
        except Cancelled:
            self.products = ()
            self.error = "Поиск отменён"
        except LiveError as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = type(exc).__name__


class MultiDiscoveryWorker(DiscoveryWorker):
    """Use existing single-market discovery serially; preserve partial successes."""

    def __init__(self, root, markets, value, limit, settings, parent, **kwargs):
        super().__init__(root, markets[0], value, limit, settings, parent, **kwargs)
        self.markets = markets
        self.warnings: tuple[str, ...] = ()

    def run(self):
        products = []
        warnings = []
        try:
            for market in self.markets:
                self.token.checkpoint()
                self.market = market
                self.products = ()
                self.error = ""
                self.report(f"Поиск: {NAMES[market]}…")
                super().run()
                self.token.checkpoint()
                products.extend(self.products)
                if self.error or not self.products:
                    warnings.append(f"{NAMES[market]}: {self.error or 'карточки не найдены'}")
        except Cancelled:
            self.products = ()
            self.error = "Поиск отменён"
            return
        except Exception as exc:  # noqa: BLE001
            self.products = ()
            self.error = type(exc).__name__
            return
        self.products = tuple(products)
        self.warnings = tuple(warnings)
        self.error = "" if products else "; ".join(warnings)



STATUS = {
    RunStatus.PENDING: "В очереди",
    RunStatus.RUNNING: "Выполняется",
    RunStatus.CANCELLING: "Отмена…",
    RunStatus.CANCELLED: "Отменена",
    RunStatus.COMPLETED: "Завершено",
    RunStatus.PARTIAL: "Частично",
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


REASONS = {
    "insufficient_reviews": "Мало отзывов",
    "insufficient_feature_coverage": "Недостаточно признаков",
    "insufficient_independent_features": "Мало независимых групп признаков",
    "insufficient_confidence": "Недостаточная достоверность данных",
}


def card_details(card: CardView) -> str:
    lines = [card.title, card.result.external_card_id,
             f"Выраженность аномалий карточки: {score_text(card.result.score)}",
             (f"Отзывов: {card.reviews}; вариантов: {card.variants}; "
              f"без определённой модели: {card.result.unknown_reviews}"),
             f"Пул исчерпан: {'да' if card.exhausted else 'нет'}"]
    if card.source != "synthetic":
        lines.extend([f"Источник: {card.source}; остановка: {card.stop_reason}",
                      f"Общий пул WB: {card.source_pool}; заявленное число: {card.source_total}",
                      f"Без SKU: {card.unattributed}; другие SKU: {card.other_sku}",
                      f"Получено: {card.collected_at}; CAPTCHA: {card.captcha_presentations}/3",
                      "Анализ только подтверждённого артикула; охват пула не гарантирован."])
    for group in card.result.groups:
        lines.extend(["", "Модель: " + " / ".join(part for part in group.model if part),
                      f"Выборка: {group.sample_size}; Аномалии: {score_text(group.score)}",
                      f"Достаточность данных: {group.confidence:.1%}; покрытие: {group.coverage:.1%}"])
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
        self.preview_worker: VariantWorker | None = None
        self.absa_runtime: AbsaRuntime | None = None
        self.browser_visibility = Event()
        self.browser_visibility.set()
        self.variant_timer = QTimer(self)
        self.variant_timer.setSingleShot(True)
        self.variant_timer.setInterval(600)
        self.variant_timer.timeout.connect(self.open_variant_preview)
        self.discovery_worker: DiscoveryWorker | None = None
        self.discovery_review_limit = 0
        self.discovery_all_reviews = False
        self.report_worker: ReportWorker | None = None
        self.result: DesktopResult | None = None
        self.queue = TaskQueue(load_capacity(root))
        self.challenge_budgets: dict[UUID, list[int]] = {}
        self.selected_id: UUID | None = None
        self.setWindowTitle("ReviewLens — анализ отзывов")
        self.resize(1120, 780)
        self.setMinimumSize(780, 560)
        central = QWidget()
        layout = QVBoxLayout(central)
        title = QLabel("ReviewLens")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch()
        self.theme_button = theme_switch(self)
        self.full_statistics = QPushButton("Развернуть статистику")
        self.full_statistics.setEnabled(False)
        self.full_statistics.clicked.connect(lambda: show_full_statistics(self))
        header.addWidget(self.full_statistics)
        header.addWidget(self.theme_button)
        layout.addLayout(header)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.market = MarketplacePicker(allow_query=False)
        self.mode = QComboBox()
        self.mode.addItem("Ссылка / артикул", False)
        self.query = QLineEdit()
        self.query.textChanged.connect(self.market.set_input)
        self.cards = LimitEdit()
        self.cards.setRange(1, limits.max_cards)
        self.cards.setValue(1)
        self.reviews = LimitEdit()
        self.reviews.setRange(1, limits.max_reviews)
        self.reviews.setValue(200)
        form.addRow("Маркетплейс", self.market)
        form.addRow("Тип ввода", self.mode)
        form.setRowVisible(self.mode, False)
        query_layout = QHBoxLayout()
        query_layout.setContentsMargins(0, 0, 0, 0)
        query_layout.addWidget(self.query, 1)
        form.addRow("Ссылка / артикул", query_layout)
        self.variants = VariantPicker()
        self.variant_view = QScrollArea()
        self.variant_view.setWidgetResizable(True)
        self.variant_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.variant_view.setWidget(self.variants)
        self._variants_compact = False
        self.variants.layoutChanged.connect(self.resize_variant_view)
        self.resize_variant_view()
        form.addRow("Вариант товара", self.variant_view)
        self.card_limit_controls = external_spin_controls(self.cards)
        self.review_limit_controls = external_spin_controls(self.reviews)
        form.addRow("Лимит карточек", self.card_limit_controls)
        form.setRowVisible(self.card_limit_controls, False)
        self.all_reviews = ContrastCheckBox("Просмотр всех отзывов")
        self.all_reviews.setObjectName("allReviewsCheck")
        self.all_reviews.setToolTip("Сбор до конца доступного источника или безопасной остановки. При ограничении доступа анализируется полученная выборка.")
        self.all_reviews.toggled.connect(lambda checked: self.review_limit_controls.setEnabled(not checked))
        self.show_browser = ContrastCheckBox("Отображать браузер")
        self.show_browser.setObjectName("showBrowserCheck")
        self.show_browser.setChecked(True)
        self.show_browser.toggled.connect(lambda checked: self.browser_visibility.set() if checked else self.browser_visibility.clear())
        toggles = QHBoxLayout()
        toggles.addWidget(self.all_reviews)
        toggles.addWidget(self.show_browser)
        toggles.addStretch()
        review_controls = QVBoxLayout()
        review_controls.setContentsMargins(0, 0, 0, 0)
        review_controls.addWidget(self.review_limit_controls)
        review_controls.addLayout(toggles)
        review_controls.addStretch()
        form.addRow("Лимит отзывов", review_controls)
        self.query.setMinimumWidth(420)
        self.query.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for control in (self.mode, self.cards, self.reviews):
            control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        for i in range(form.count()):
            control = form.itemAt(i).widget()
            if isinstance(control, QComboBox):
                control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
                control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            elif isinstance(control, QSpinBox):
                control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.input_panel = QWidget()
        self.input_layout = QVBoxLayout(self.input_panel)
        self.input_layout.setContentsMargins(0, 0, 0, 0)
        self.input_layout.addLayout(form)
        self.input_form = form
        self.main_layout = layout
        layout.addWidget(self.input_panel)
        actions = QHBoxLayout()
        self.start_button = QPushButton("Начать анализ")
        self.cancel_discovery = QPushButton("Отменить поиск")
        self.cancel_discovery.setEnabled(False)
        self.demo_button = QPushButton("Демо аномалий WB (60 отзывов)")
        self.demo_button.setEnabled(limits.max_reviews >= 60)
        self.demo_available = False
        self.demo_button.hide()
        actions.addStretch()
        actions.addWidget(self.start_button)
        actions.addWidget(self.cancel_discovery)
        actions.addWidget(self.demo_button)
        actions.addStretch()
        self.input_layout.addLayout(actions)
        self.input_actions = actions
        sidebar = QWidget()
        sidebar.setObjectName("sessionSidebar")
        self.sidebar = sidebar
        self.side_layout = side_layout = QVBoxLayout(sidebar)
        sidebar.setMinimumWidth(205)
        sidebar.setMaximumWidth(285)
        side_layout.setContentsMargins(10, 10, 10, 10)
        side_layout.setSpacing(6)
        self.task_status = StatusLabel("Нет запущенных задач")
        self.task_status.setWordWrap(True)
        side_layout.addWidget(self.task_status)
        self.cancel_button = QPushButton("Отменить задачу")
        self.clear_button = QPushButton("Очистить завершённые")
        self.export_button = QPushButton("Экспорт отчёта")
        for control in (self.cancel_button, self.clear_button, self.export_button):
            side_layout.addWidget(control)
        self.status = StatusLabel("Готово к запуску")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.input_layout.addWidget(self.status)
        self.timer_498_view = QWidget()
        timer_layout = QHBoxLayout(self.timer_498_view)
        timer_layout.setContentsMargins(0, 0, 0, 0)
        self.timer_498_label = QLabel()
        self.timer_498_label.setWordWrap(True)
        self.timer_498_reset = QPushButton("Сбросить таймер")
        self.timer_498_reset.clicked.connect(self.reset_498_timer)
        timer_layout.addWidget(self.timer_498_label, 1)
        timer_layout.addWidget(self.timer_498_reset)
        self.input_layout.addWidget(self.timer_498_view)
        self.timer_498_poll = QTimer(self)
        self.timer_498_poll.setInterval(250)
        self.timer_498_poll.timeout.connect(self.refresh_498_timer)
        self.timer_498_poll.start()
        self.refresh_498_timer()
        self.input_layout.addWidget(self.progress)
        side_layout.addStretch()
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.card_picker = QComboBox()
        self.card_picker.setAccessibleName('Выбрать товар для просмотра статистики')
        self.card_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.card_picker.setMinimumContentsLength(12)
        self.card_picker.hide()
        self.analytics = StatisticsPanel(FEATURE_NAMES, extra_fields=EXTRA_CARD_FIELDS, feedback_root=self.root)
        self.analytics.setMinimumHeight(180)
        right_layout.addWidget(self.card_picker)
        right_layout.addWidget(self.analytics, 1)
        workspace = QSplitter(Qt.Orientation.Horizontal)
        self.workspace = workspace
        self.sidebar_scroll = QScrollArea()
        self.sidebar_scroll.setWidgetResizable(True)
        self.sidebar_scroll.setObjectName("sessionSidebarScroll")
        self.sidebar_scroll.setWidget(sidebar)
        self.sidebar_scroll.setMinimumWidth(205)
        self.sidebar_scroll.setMaximumWidth(295)
        workspace.addWidget(self.sidebar_scroll)
        workspace.addWidget(right)
        self.sidebar_scroll.hide()
        workspace.setStretchFactor(0, 0)
        workspace.setStretchFactor(1, 1)
        workspace.setSizes([235, 925])
        layout.addWidget(workspace, 1)
        self.setCentralWidget(central)
        self.start_button.clicked.connect(self.start)
        self.cancel_discovery.clicked.connect(self.stop_discovery)
        self.demo_button.clicked.connect(self.start_showcase)
        self.market.selectionChanged.connect(self.update_hint)
        self.mode.currentIndexChanged.connect(self.update_hint)
        self.card_picker.currentIndexChanged.connect(self.show_details)
        self.query.textChanged.connect(self.on_variant_input)
        self.variants.currentItemChanged.connect(self.on_variant_selected)
        self.cancel_button.clicked.connect(self.cancel_selected)
        self.clear_button.clicked.connect(self.clear_finished)
        self.export_button.clicked.connect(self.export_selected)
        self.update_hint()
        self.refresh_queue()

    @Slot()
    def update_hint(self) -> None:
        self.query.setPlaceholderText("Вставьте ссылку или введите артикул")
    def refresh_queue(self) -> None:
        tasks = self.queue.tasks
        active_id = self.queue.active_id
        task = self.queue.get(active_id) if active_id is not None else (tasks[-1] if tasks else None)
        self.task_status.setText(STATUS[task.run.status] if task else "Нет запущенных задач")
        self.show_task(task)
        has_space = self.queue.has_capacity
        self.start_button.setEnabled(has_space and self.discovery_worker is None)
        self.cancel_discovery.setEnabled(self.discovery_worker is not None or self.queue.active_id is not None)
        self.demo_button.setEnabled(has_space and self.demo_available)
        self.clear_button.setEnabled(any(t.run.status in TERMINAL for t in tasks))

    def show_task(self, task: Task | None) -> None:
        self.selected_id = task.run.id if task else None
        status = task.run.status if task else None
        self.cancel_button.setEnabled(status in (RunStatus.PENDING, RunStatus.RUNNING))
        self.export_button.setEnabled(
            status in (RunStatus.COMPLETED, RunStatus.PARTIAL) and task is not None and task.result is not None
            and self.report_worker is None,
        )
        self.result = None
        self.card_picker.clear()
        self.card_picker.hide()
        self.analytics.clear_card()
        if task is not None and task.result is not None:
            self.show_result(task.result)
        elif task is not None and task.message:
            self.analytics.show_message(f"Ошибка анализа: {task.message}")

    @Slot()
    def export_selected(self) -> None:
        if self.selected_id is None or self.report_worker is not None:
            return
        task = self.queue.get(self.selected_id)
        if task.run.status not in (RunStatus.COMPLETED, RunStatus.PARTIAL) or task.result is None:
            return
        row = self.card_picker.currentIndex()
        title = clean_text(task.result.cards[row].title) if 0 <= row < len(task.result.cards) else None
        self.report_worker = ReportWorker(self.root, task, self, title=title, dark=self.theme_button.isChecked())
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
            show_report_actions(self, destination)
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
    def clear_finished(self) -> None:
        self.queue.clear_finished()
        self.refresh_queue()

    @Slot()
    def refresh_498_timer(self):
        state = http_498_timer(Marketplace.WB)
        self.timer_498_view.setVisible(state is not None)
        if state is not None:
            seconds, resettable = state
            self.timer_498_label.setText(f"HTTP 498 · {seconds} с" if resettable else f"HTTP 498 · пауза WB {seconds} с")
            self.timer_498_reset.setEnabled(resettable)
            self.timer_498_reset.setToolTip("" if resettable else "Идёт пауза, заданная Wildberries")

    @Slot()
    def reset_498_timer(self):
        if reset_http_498_timer(Marketplace.WB):
            self.status.setText("Локальный таймер HTTP 498 сброшен")
        self.refresh_498_timer()

    def validate_limits(self):
        if not self.all_reviews.isChecked() and not self.reviews.hasAcceptableInput():
            self.status.setText('Введите целые положительные числа в допустимых пределах (см. подсказки полей).')
            return False
        return True

    def compact_analysis_layout(self):
        if self.input_panel.parentWidget() is self.sidebar:
            return
        self.main_layout.removeWidget(self.input_panel)
        self.side_layout.insertWidget(0, self.input_panel)
        self.sidebar_scroll.show()
        self._variants_compact = True
        self.variants.set_compact()
        self.resize_variant_view()
        self.input_panel.show()
        self.input_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.market.hint.hide()
        self.query.setMinimumWidth(0)
        self.query.setMaximumWidth(290)
        self.mode.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.mode.setMaximumWidth(290)
        self.sidebar.setMaximumWidth(390)
        self.sidebar.setMinimumWidth(0)
        self.sidebar_scroll.setMinimumWidth(350)
        self.sidebar_scroll.setMaximumWidth(400)
        self.workspace.setSizes([350, max(430, self.width() - 350)])
        self.input_actions.setDirection(QBoxLayout.Direction.LeftToRight)
        for index in reversed(range(self.input_actions.count())):
            if self.input_actions.itemAt(index).spacerItem() is not None:
                self.input_actions.takeAt(index)
        self.input_actions.setAlignment(Qt.AlignmentFlag.AlignHCenter)

    @Slot()
    def resize_variant_view(self):
        height = self.variants.sizeHint().height() + 2 * self.variant_view.frameWidth()
        self.variant_view.setFixedHeight(height if self._variants_compact else min(height, 308))

    def variant_input(self):
        value = self.query.text().strip()
        try:
            market, sku, path = parse_input(Marketplace.WB, value)
        except (ValueError, LiveError):
            return None
        if sku is None:
            return None
        return market, sku, value if "://" in value else "https://www.wildberries.ru" + path

    @Slot()
    def on_variant_input(self):
        if self.worker is not None:
            return
        entered = self.variant_input()
        if self.preview_worker is not None:
            if entered is not None and entered[2] == self.preview_worker.value:
                return
            self.preview_worker.token.cancel()
        self.variants.set_variants(())
        self.variant_timer.start()

    @Slot()
    def open_variant_preview(self):
        entered = self.variant_input()
        if entered is None or self.worker is not None or self.preview_worker is not None or self.discovery_worker is not None:
            return
        market, sku, value = entered
        try:
            if load_settings(self.root).cache.default_mode in (CacheMode.OFFLINE, CacheMode.REANALYZE):
                return
        except ConfigurationError:
            return
        self.status.setText("Загрузка вариантов товара…")
        worker = VariantWorker(self.root, value, market, sku, self.browser_visibility, self, absa_runtime=self.absa_runtime)
        self.preview_worker = worker
        self.cancel_discovery.setEnabled(True)
        worker.options.connect(self.variant_options)
        worker.progress.connect(self.variant_progress)
        worker.finished.connect(self.variant_finished)
        worker.start()

    @Slot(object)
    def variant_options(self, variants):
        if self.preview_worker is self.sender() and not self.preview_worker.token.cancelled:
            self.variants.set_variants(variants)

    @Slot()
    def on_variant_selected(self):
        if self.worker is None and self.preview_worker is None:
            self.open_variant_preview()
        if self.preview_worker is not None and self.worker is None:
            self.preview_worker.select(self.variants.selected_sku())

    @Slot(str)
    def variant_progress(self, text):
        if self.preview_worker is self.sender() and not self.preview_worker.token.cancelled:
            self.status.setText(text)

    @Slot()
    def variant_finished(self):
        preview = self.preview_worker
        if preview is None:
            return
        self.preview_worker = None
        if preview is self.worker:
            self.variants.setEnabled(True)
            self.finished()
            return
        preview.deleteLater()
        self.variants.set_variants(())
        self.refresh_queue()
        if preview.error and not preview.token.cancelled:
            self.status.setText(preview.error)
        self.start_next()
        entered = self.variant_input()
        if entered is not None and entered[2] != preview.value:
            self.variant_timer.start()

    @Slot()
    def start(self) -> None:
        if self.discovery_worker is not None or not self.validate_limits():
            return
        self.launch(False)

    @Slot()
    def stop_discovery(self):
        if self.discovery_worker is not None:
            self.discovery_worker.token.cancel()
            self.status.setText("Отмена поиска…")
        elif self.queue.active_id is not None:
            self.queue.cancel(self.queue.active_id)
            self.refresh_queue()
        elif self.preview_worker is not None:
            self.preview_worker.token.cancel()

    @Slot()
    def discovery_finished(self):
        worker = self.discovery_worker
        if worker is None:
            return
        self.discovery_worker = None
        self.cancel_discovery.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        products, error, settings = worker.products, worker.error, worker.settings
        try:
            worker.token.checkpoint()
        except Cancelled:
            products, error = (), "Поиск отменён"
        warnings = getattr(worker, "warnings", ())
        worker.deleteLater()
        self.refresh_queue()
        if error or not products:
            self.status.setText(error or "Карточки не найдены")
            self.start_next()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Выберите товары")
        dialog.resize(700, 420)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Выберите один или несколько артикулов для анализа"))
        items = QListWidget()
        items.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        if warnings:
            warning_label = StatusLabel("Частичный поиск: " + "; ".join(warnings))
            warning_label.setTextFormat(Qt.TextFormat.PlainText)
            warning_label.setWordWrap(True)
            layout.addWidget(warning_label)
        for product in products:
            items.addItem(clean_text(f"{NAMES[product.marketplace]} · {product.title} · {product.sku}"))
        items.setCurrentRow(0)
        layout.addWidget(items)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for index in items.selectedIndexes():
                product = products[index.row()]
                host = "https://www.wildberries.ru"
                try:
                    task = self.queue.submit(AnalysisRequest(product.marketplace, host + product.path, True,
                                                             1, self.discovery_review_limit, live=True,
                                                             all_reviews=self.discovery_all_reviews,
                                                             source_mode="browser"), settings)
                except ValueError:
                    self.status.setText("Очередь заполнена")
                    break
                self.selected_id = task.run.id
        self.refresh_queue()
        self.start_next()

    @Slot()
    def start_showcase(self) -> None:
        if not self.demo_available:
            return
        self.mode.setCurrentIndex(0)
        self.query.setText("headphones")
        self.market.setCurrentIndex(0)
        self.cards.setValue(1)
        self.reviews.setValue(max(60, self.reviews.value()))
        self.launch(True)


    def launch(self, showcase: bool) -> None:
        value = self.query.text().strip()
        self.market.set_input(value)
        selection_error = self.market.selection_error()
        if selection_error:
            self.status.setText(selection_error)
            return
        if not value:
            self.status.setText("Введите ссылку или артикул")
            return
        try:
            market, sku, path = parse_input(Marketplace(self.market.currentData()), value)
        except (ValueError, LiveError):
            self.status.setText("Некорректный ввод товара")
            return
        if sku is None:
            self.status.setText("Поиск по названию отключён. Введите ссылку или артикул.")
            return
        if "://" not in value:
            value = "https://www.wildberries.ru" + path
        request = AnalysisRequest(market, value, True,
                                  1,
                                  self.reviews.value(), False, live=True,
                                  all_reviews=self.all_reviews.isChecked() and not showcase,
                                  show_browser=self.show_browser.isChecked(),
                                  source_mode="browser")
        if self.worker is None and self.preview_worker is None:
            self.variant_timer.stop()
            self.open_variant_preview()
            if self.preview_worker is None and self.variants.selected_sku() is not None:
                self.status.setText("Для выбранного варианта нужна открытая страница Wildberries.")
                return
        try:
            task = self.queue.submit(request, load_settings(self.root))
        except (ConfigurationError, ValueError):
            self.status.setText("Не удалось добавить задачу: проверьте настройки и ёмкость очереди")
            return
        self.selected_id = task.run.id
        self.refresh_queue()
        self.start_next()

    def start_next(self) -> None:
        if self.worker is not None or self.discovery_worker is not None:
            return
        if self.preview_worker is not None:
            pending = next((task for task in self.queue.tasks if task.run.status == RunStatus.PENDING), None)
            if pending is None:
                return
            if self.preview_worker.token.cancelled or pending.request.value != self.preview_worker.value:
                self.preview_worker.token.cancel()
                return
        started = self.queue.start_next()
        if started is None:
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            return
        task, token = started
        self.compact_analysis_layout()
        self.progress.setRange(0, 0)
        self.status.setText("Запуск анализа…")
        if self.preview_worker is not None:
            self.worker = self.preview_worker
            self.variants.setEnabled(False)
            self.preview_worker.analyze(task, token, self.variants.selected_sku())
            self.refresh_queue()
            return
        self.worker = AnalysisWorker(self.root, task, token, self,
                                     self.challenge_budgets.setdefault(task.run.job_id, [0]),
                                     absa_runtime=self.absa_runtime)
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
        self.card_picker.blockSignals(True)
        try:
            self.card_picker.clear()
            for card in result.cards:
                self.card_picker.addItem(clean_text(card.title))
            if result.cards:
                self.card_picker.setCurrentIndex(0)
        finally:
            self.card_picker.blockSignals(False)
        self.card_picker.setVisible(len(result.cards) > 1)
        self.show_details()
        if not result.cards:
            self.analytics.show_message("Карточки не найдены")

    @Slot()
    def show_details(self) -> None:
        row = self.card_picker.currentIndex()
        available = self.result is not None and 0 <= row < len(self.result.cards)
        self.full_statistics.setEnabled(available)
        if available:
            self.analytics.show_card(self.result.cards[row], self.result)
        else:
            self.analytics.clear_card()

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
        entered = self.variant_input()
        if self.worker is None and entered is not None and entered[2] != task.request.value:
            self.variants.set_variants(())
            self.variant_timer.start()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.report_worker is not None:
            self.status.setText("Экспорт ещё выполняется…")
            event.ignore()
        elif self.worker is not None or self.discovery_worker is not None:
            self.status.setText("Отмените задачи или дождитесь их окончания перед закрытием")
            event.ignore()
        elif self.preview_worker is not None:
            self.variant_timer.stop()
            self.preview_worker.token.cancel()
            self.preview_worker.finished.connect(self.close)
            event.ignore()
        else:
            event.accept()


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens Desktop")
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
        from PySide6.QtCore import QCoreApplication, QEvent
        from shiboken6 import delete, isValid

        print("GUI CONSTRUCTION OK", flush=True)
        window.variant_timer.stop()
        if not window.close():
            print("GUI CLOSE FAILED", flush=True)
            return 1
        print("GUI CLOSE OK", flush=True)
        # Delete the widget while QApplication still owns a live Qt runtime.
        # Do not forcibly destroy QApplication via app.shutdown(): Qt and
        # Shiboken still have application-owned objects during Python teardown.
        if isValid(window):
            delete(window)
        del window
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        app.quit()
        print("GUI WIDGET CLEANUP OK", flush=True)
        return 0
    window.showMaximized()
    def warm_model():
        window.absa_runtime = AbsaRuntime(window.root)

    QTimer.singleShot(0, window, warm_model)
    try:
        return app.exec()
    finally:
        if window.absa_runtime is not None:
            window.absa_runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
