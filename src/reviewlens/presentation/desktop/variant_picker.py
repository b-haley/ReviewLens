"""Display the available Wildberries filters and reuse their browser session."""

import asyncio
from dataclasses import replace
from math import ceil
from queue import Empty, SimpleQueue
from time import perf_counter

from PySide6.QtCore import QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QPainter,
    QPixmap,
    QTextDocument,
    QTextOption,
)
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

from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.scheduler import CancellationToken
from reviewlens.collection.marketplaces.wb.contracts import ContractError, LiveError
from reviewlens.collection.marketplaces.wb.dom_pool import (
    analyze_dom_snapshot,
    collect_pool,
    same_product,
)
from reviewlens.collection.marketplaces.wb.transport import LiveConfig
from reviewlens.collection.marketplaces.wb.wb_variants import (
    choose_variant,
    single_variant_product_image,
    variants_on_page,
)

_CARD_WIDTH = 126
_PHOTO_SIZE = QSize(72, 86)
_CARD_MARGIN = 6
_SINGLE_VARIANT = "В карточке товара доступен только 1 вариант"


class VariantCaption(QLabel):
    def __init__(self, title, parent):
        super().__init__(title, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.ensurePolished()
        self.document = QTextDocument(self)
        self.document.setDocumentMargin(0)
        self.document.setDefaultFont(self.font())
        option = self.document.defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        option.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.document.setDefaultTextOption(option)
        self.document.setPlainText(title)
        self.document.setTextWidth(_CARD_WIDTH - 2 * _CARD_MARGIN)
        self.setFixedSize(int(self.document.textWidth()), max(44, ceil(self.document.size().height())))

    def paintEvent(self, event):
        painter = QPainter(self)
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette = self.palette()
        self.document.documentLayout().draw(painter, context)
        painter.end()


class VariantCard(QToolButton):
    def __init__(self, title, parent):
        super().__init__(parent)
        self.setText(title)
        self.setAccessibleName(title)
        self.setCheckable(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_CARD_MARGIN, _CARD_MARGIN, _CARD_MARGIN, _CARD_MARGIN)
        layout.setSpacing(5)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedHeight(_PHOTO_SIZE.height())
        self.caption = VariantCaption(title, self)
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
        self.single_note = QLabel(_SINGLE_VARIANT)
        self.single_note.setWordWrap(True)
        self.single_note.setFixedWidth(180)
        self.single_note.hide()
        self.setStyleSheet("""
            QToolButton { border: 1px solid palette(mid); border-radius: 0; }
            QToolButton:checked { border: 2px solid #a21caf; background: palette(base); color: palette(text); }
            QToolButton:focus { border-color: #2563eb; }
        """)
        self.thumbnails = QNetworkAccessManager(self)
        self.generation = 0
        self.set_variants(())

    def set_variants(self, variants, product_image=None):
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
        self.grid.removeWidget(self.single_note)
        self.single_note.hide()
        if len(variants) == 1:
            if product_image:
                self._thumbnail(product_image, selected_button, self.generation)
            self.grid.addWidget(self.single_note, 0, 1, Qt.AlignmentFlag.AlignVCenter)
            self.single_note.show()
        else:
            for variant in variants:
                button = self._button(variant.title, variant.sku)
                button.setToolTip(f"{variant.title} · {variant.sku}")
                if variant.image:
                    self._thumbnail(variant.image, button, self.generation)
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

    def _thumbnail(self, url, button, generation):
        request = QNetworkRequest(QUrl(url))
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
    options = Signal(object, object)

    def __init__(self, root, value, market, sku, visibility, parent, *, absa_runtime=None, runtime=None):
        super().__init__(parent)
        self.root, self.value, self.market, self.sku = root, value, market, sku
        self.visibility = visibility
        self.absa_runtime = absa_runtime
        self.runtime = runtime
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
        variants = await variants_on_page(page, wait_seconds=3)
        product_image = await single_variant_product_image(page, self.sku, variants)
        guard()
        lookup = {variant.sku: variant for variant in variants}
        self.options.emit(variants, product_image)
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
            if sku is not None or len(variants) > 1:
                self.report("Wildberries: подтверждение выбранного варианта…")
                await choose_variant(page, sku, guard=guard, timeout=cfg.browser_observe_seconds)
            if action == "analyze":
                self.started_collection = perf_counter()
                request = self.task.request
                return lookup.get(sku), None if request.all_reviews else request.review_limit
            self.report(f"Вариант: {lookup[sku].title if sku is not None else 'Все'}")

    async def _run(self, absa_runtime):
        cfg = LiveConfig.load(self.root)
        snapshot = await collect_pool(
            self.root, cfg, self.market, self.sku, self.value, None, self.report,
            prepare=lambda page, guard: self._prepare(page, guard, cfg), visible=self.visibility.is_set,
        )
        elapsed = perf_counter() - self.started_collection
        result = await analyze_dom_snapshot(
            self.root, self.task.request, self.task.settings, self.market, self.sku,
            self.report, snapshot, elapsed, absa_runtime=absa_runtime,
        )
        return replace(result, elapsed_seconds=perf_counter() - self.started_collection)

    def run(self):
        try:
            async def execute(absa):
                return await run_cancellable(self._run(absa), self)

            operation = self.runtime.execute(execute) if self.runtime else execute(self.absa_runtime)
            self.result = asyncio.run(operation)
        except LiveError as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = type(exc).__name__
