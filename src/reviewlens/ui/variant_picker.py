"""Display the available Wildberries filters and reuse their browser session."""

import asyncio
from dataclasses import replace
from queue import Empty, SimpleQueue
from time import perf_counter

from PySide6.QtCore import QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QLabel,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from reviewlens.marketplaces.live.contracts import ContractError, LiveError
from reviewlens.marketplaces.live.dom_pool import (
    analyze_dom_snapshot,
    collect_pool,
    same_product,
)
from reviewlens.marketplaces.live.transport import LiveConfig
from reviewlens.marketplaces.live.wb_variants import choose_variant, variants_on_page
from reviewlens.orchestration.async_cancel import run_cancellable
from reviewlens.orchestration.scheduler import CancellationToken

_CARD_WIDTH = 126
_PHOTO_SIZE = QSize(72, 86)


class VariantCard(QToolButton):
    def __init__(self, title, parent):
        super().__init__(parent)
        self.setText(title)
        self.setAccessibleName(title)
        self.setCheckable(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedHeight(_PHOTO_SIZE.height())
        self.caption = QLabel(title)
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.caption.setWordWrap(True)
        self.caption.setFixedHeight(max(44, self.caption.fontMetrics().lineSpacing() * 3))
        for label in (self.photo, self.caption):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(label)
        self.setFixedSize(_CARD_WIDTH, layout.sizeHint().height())

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)


class VariantPicker(QWidget):
    currentItemChanged = Signal()
    layoutChanged = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Вариант товара")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._columns = 0
        self._compact = False
        self.buttons = QButtonGroup(self)
        self.buttons.buttonClicked.connect(lambda _: self.currentItemChanged.emit())
        self.skus = {}
        self.setStyleSheet("""
            QToolButton { border: 1px solid palette(mid); border-radius: 0; }
            QToolButton:checked { border: 2px solid #a21caf; background: palette(base); color: palette(text); }
            QToolButton:focus { border-color: #2563eb; }
        """)
        self.thumbnails = QNetworkAccessManager(self)
        self.generation = 0
        self.set_variants(())

    def set_variants(self, variants):
        selected = self.selected_sku()
        self.generation += 1
        for button in self.buttons.buttons():
            self.buttons.removeButton(button)
            self.grid.removeWidget(button)
            button.hide()
            button.setParent(None)
            button.deleteLater()
        self.skus.clear()
        selected_button = self._button("Все", None)
        for variant in variants:
            button = self._button(variant.title, variant.sku)
            button.setToolTip(f"{variant.title} · {variant.sku}")
            self._thumbnail(variant, button, self.generation)
            if variant.sku == selected:
                selected_button = button
        selected_button.setChecked(True)
        self._reflow(force=True)

    def set_compact(self):
        self._compact = True
        self._reflow()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()

    def _reflow(self, *, force=False):
        buttons = tuple(self.skus)
        if not buttons:
            return
        width = self.contentsRect().width()
        spacing = self.grid.horizontalSpacing()
        columns = min(len(buttons), 8, max(1, (width + spacing) // (_CARD_WIDTH + spacing)))
        if self._compact:
            columns = min(columns, 2)
        if not force and columns == self._columns:
            return
        self._columns = columns
        for position, button in enumerate(buttons):
            self.grid.addWidget(button, position // columns, position % columns)
            # Include newly added buttons in sizeHint before the scroll area resizes.
            button.show()
        self.updateGeometry()
        self.layoutChanged.emit()

    def _button(self, title, sku):
        button = VariantCard(title, self)
        self.buttons.addButton(button)
        self.skus[button] = sku
        return button

    def selected_sku(self):
        return self.skus.get(self.buttons.checkedButton())

    def _thumbnail(self, variant, button, generation):
        request = QNetworkRequest(QUrl(variant.image))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = self.thumbnails.get(request)
        reply.setReadBufferSize(400001)
        data = bytearray()
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.timeout.connect(reply.abort)
        timer.start(8000)

        def read():
            data.extend(bytes(reply.readAll()))
            if len(data) > 400000 or generation != self.generation:
                reply.abort()

        def done():
            timer.stop()
            read()
            if generation == self.generation and reply.error() == QNetworkReply.NetworkError.NoError:
                image = QPixmap()
                if image.loadFromData(bytes(data)):
                    button.photo.setPixmap(image.scaled(_PHOTO_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
            reply.deleteLater()

        reply.readyRead.connect(read)
        reply.finished.connect(done)


class VariantWorker(QThread):
    progress = Signal(str)
    options = Signal(object)

    def __init__(self, root, value, market, sku, visibility, parent, *, absa_runtime=None):
        super().__init__(parent)
        self.root, self.value, self.market, self.sku = root, value, market, sku
        self.visibility = visibility
        self.absa_runtime = absa_runtime
        self.token = CancellationToken()
        self.job_token = None
        self.task = None
        self.events = SimpleQueue()
        self.result = None
        self.error = ""
        self.started_collection = None

    def select(self, sku):
        self.events.put(("select", sku))

    def analyze(self, task, token, sku):
        self.job_token = token
        self.task = task
        self.events.put(("analyze", sku))

    def checkpoint(self):
        self.token.checkpoint()
        if self.job_token is not None:
            self.job_token.checkpoint()

    def report(self, text):
        self.checkpoint()
        self.progress.emit(text)

    async def _prepare(self, page, check_access, cfg):
        def guard():
            self.checkpoint()
            check_access()
            if page.is_closed() or not same_product(page.url, self.market, self.sku):
                raise ContractError("Открыта другая страница. Введите артикул заново.")

        guard()
        variants = await variants_on_page(page)
        lookup = {variant.sku: variant for variant in variants}
        self.options.emit(variants)
        self.report("Варианты загружены. Выберите вариант и начните анализ.")
        while True:
            guard()
            try:
                action, sku = self.events.get_nowait()
            except Empty:
                await asyncio.sleep(.2)
                continue
            if sku is not None and sku not in lookup:
                raise ContractError("Выбранный вариант отсутствует на странице Wildberries.")
            if sku is not None or variants:
                self.report("Wildberries: подтверждение выбранного варианта…")
                await choose_variant(page, sku, guard=guard, timeout=cfg.browser_observe_seconds)
            if action == "analyze":
                self.started_collection = perf_counter()
                request = self.task.request
                return lookup.get(sku), None if request.all_reviews else request.review_limit
            self.report(f"Вариант: {lookup[sku].title if sku is not None else 'Все'}")

    async def _run(self):
        cfg = LiveConfig.load(self.root)
        snapshot = await collect_pool(
            self.root, cfg, self.market, self.sku, self.value, None, self.report,
            prepare=lambda page, guard: self._prepare(page, guard, cfg), visible=self.visibility.is_set,
        )
        elapsed = perf_counter() - self.started_collection
        result = await analyze_dom_snapshot(
            self.root, self.task.request, self.task.settings, self.market, self.sku,
            self.report, snapshot, elapsed, absa_runtime=self.absa_runtime,
        )
        return replace(result, elapsed_seconds=perf_counter() - self.started_collection)

    def run(self):
        try:
            self.result = asyncio.run(run_cancellable(self._run(), self))
        except LiveError as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = type(exc).__name__
