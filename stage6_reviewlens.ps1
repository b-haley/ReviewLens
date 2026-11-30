# ReviewLens stage 6A: PySide6 desktop for synthetic data.
# Windows PowerShell 5.1 / 7. No database or Git operations.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$python = Join-Path $Root '.venv/Scripts/python.exe'
foreach ($required in @('src/reviewlens/config/loader.py', 'src/reviewlens/collectors/wb.py', 'src/reviewlens/collectors/ozon.py', 'src/reviewlens/scoring/statistical.py', 'src/reviewlens/cli/analyze.py', 'tests/fixtures/wb/synthetic.json', 'tests/fixtures/ozon/synthetic.json', 'config/collection.yaml')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $required) -PathType Leaf)) {
        throw "Required stage 1-5 file missing: $required"
    }
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing.'
}
$files = [ordered]@{}
$files['src/reviewlens/ui/service.py'] = @'
"""Synthetic-only desktop use case; independent of Qt and storage."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from reviewlens.cli.analyze import showcase
from reviewlens.collectors.ozon import collect_ozon
from reviewlens.collectors.wb import collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CardSort, Marketplace, ReviewSort
from reviewlens.marketplaces.ozon.adapter import FixtureOzonSource
from reviewlens.marketplaces.ozon.identity import parse_product_url as parse_ozon_url
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.identity import parse_product_url as parse_wb_url
from reviewlens.normalization.ozon_reviews import normalize_review as normalize_ozon
from reviewlens.normalization.wb_reviews import normalize_review as normalize_wb
from reviewlens.scoring.statistical import CardScore, analyze_card


@dataclass(frozen=True, slots=True)
class AnalysisRequest:
    marketplace: Marketplace
    value: str
    by_url: bool
    card_limit: int
    review_limit: int
    showcase: bool = False


@dataclass(frozen=True, slots=True)
class CardView:
    title: str
    reviews: int
    variants: int
    exhausted: bool
    result: CardScore


@dataclass(frozen=True, slots=True)
class DesktopResult:
    marketplace: Marketplace
    algorithm_version: str
    cards: tuple[CardView, ...]


def _ignore_progress(message: str) -> None:
    pass


async def analyze_request(
    root: Path, request: AnalysisRequest, progress: Callable[[str], None] = _ignore_progress,
) -> DesktopResult:
    settings = load_settings(root)
    limits = settings.collection.limits
    if not request.value.strip():
        raise ValueError("Укажите запрос или URL")
    if not (1 <= request.card_limit <= limits.max_cards
            and 1 <= request.review_limit <= limits.max_reviews):
        raise ValueError("Лимиты выходят за пределы конфигурации")
    if request.marketplace not in (Marketplace.WB, Marketplace.OZON):
        raise ValueError("Неизвестный маркетплейс")
    cfg = settings.wb if request.marketplace == Marketplace.WB else settings.ozon
    if not cfg.enabled or cfg.source.mode != "synthetic":
        raise ValueError("Доступен только включённый synthetic-источник")
    sorting = settings.collection.sorting
    if (sorting.default_card_sort != CardSort.RELEVANCE
            or sorting.default_review_sort != ReviewSort.NEWEST):
        raise ValueError("Синтетический источник поддерживает relevance/newest")
    if request.showcase and (request.marketplace != Marketplace.WB or request.by_url
                             or request.review_limit < 60):
        raise ValueError("Демонстрация требует WB, поиск и лимит не менее 60 отзывов")
    value = request.value.strip()
    query = None if request.by_url else value
    pages = settings.collection.pagination.max_pages_per_scope
    cards: list[CardView] = []
    progress("Сбор синтетических карточек и отзывов…")
    if request.marketplace == Marketplace.WB:
        wb_source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
        wb_batches = await collect_wb(
            wb_source, query=query, nm_id=parse_wb_url(value) if request.by_url else None,
            card_limit=request.card_limit, review_limit=request.review_limit, max_pages=pages,
        )
        if request.showcase:
            if not wb_batches or not wb_batches[0].variants:
                raise ValueError("Нет карточки для демонстрации")
            wb_batches = (showcase(wb_batches[0]),)
        progress("Нормализация и статистический анализ…")
        for batch in wb_batches:
            revisions = tuple(normalize_wb(raw, batch.card, batch.variants,
                                           settings.app.normalization_version)[1]
                              for raw in batch.reviews)
            result = analyze_card(batch.card, batch.variants, revisions, settings,
                                  exhausted=batch.exhausted, min_reviews=limits.default_min_reviews)
            cards.append(CardView(batch.card.title, len(revisions), len(batch.variants),
                                  batch.exhausted, result))
    else:
        ozon_source = FixtureOzonSource.from_file(root / "tests/fixtures/ozon/synthetic.json")
        ozon_batches = await collect_ozon(
            ozon_source, query=query, sku=parse_ozon_url(value) if request.by_url else None,
            card_limit=request.card_limit, review_limit=request.review_limit, max_pages=pages,
        )
        progress("Нормализация и статистический анализ…")
        for ozon_batch in ozon_batches:
            revisions = tuple(normalize_ozon(raw, ozon_batch.card, ozon_batch.variants,
                                             settings.app.normalization_version)[1]
                              for raw in ozon_batch.reviews)
            result = analyze_card(ozon_batch.card, ozon_batch.variants, revisions, settings,
                                  exhausted=ozon_batch.exhausted,
                                  min_reviews=limits.default_min_reviews)
            cards.append(CardView(ozon_batch.card.title, len(revisions), len(ozon_batch.variants),
                                  ozon_batch.exhausted, result))
    return DesktopResult(request.marketplace, settings.app.algorithm_version, tuple(cards))
'@
$files['src/reviewlens/ui/app.py'] = @'
"""Desktop entry point: python -m reviewlens.ui.app."""

import argparse
import asyncio
import sys
from pathlib import Path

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
from reviewlens.domain.enums import Marketplace
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.ui.service import AnalysisRequest, CardView, DesktopResult, analyze_request


class AnalysisWorker(QThread):
    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, root: Path, request: AnalysisRequest, parent: QWidget) -> None:
        super().__init__(parent)
        self.root = root
        self.request = request

    def run(self) -> None:
        try:
            result = asyncio.run(analyze_request(self.root, self.request, self.progress.emit))
        except Exception as exc:  # noqa: BLE001 -- thread boundary, never expose input or secrets
            self.failed.emit(type(exc).__name__)
        else:
            self.succeeded.emit(result)


def score_text(score: float | None) -> str:
    return "Недостаточно данных" if score is None else f"{score:.2f} / 100"


FEATURE_NAMES = {
    "exact_duplicate_ratio": "Точные дубликаты",
    "near_duplicate_ratio": "Похожие тексты",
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
             f"Отзывов: {card.reviews}; вариантов: {card.variants}; "
             f"без определённой модели: {card.result.unknown_reviews}",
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
        self.result: DesktopResult | None = None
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
        notice.setStyleSheet("font-weight: bold;")
        layout.addWidget(notice)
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
        self.start_button = QPushButton("Запустить анализ")
        self.demo_button = QPushButton("Демо аномалий WB (60 отзывов)")
        self.demo_button.setEnabled(limits.max_reviews >= 60)
        self.demo_available = limits.max_reviews >= 60
        actions.addWidget(self.start_button)
        actions.addWidget(self.demo_button)
        actions.addStretch()
        layout.addLayout(actions)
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

    @Slot()
    def update_hint(self) -> None:
        wb = self.market.currentData() == Marketplace.WB.value
        if self.mode.currentData():
            self.query.setText("https://www.wildberries.ru/catalog/910002/detail.aspx" if wb
                               else "https://www.ozon.ru/product/demo-speaker-930002/")
        else:
            self.query.setText("headphones" if wb else "speakers")

    def set_busy(self, busy: bool) -> None:
        for control in (self.market, self.mode, self.query, self.cards, self.reviews, self.start_button):
            control.setEnabled(not busy)
        self.demo_button.setEnabled(not busy and self.demo_available)
        self.progress.setRange(0, 0 if busy else 1)
        self.progress.setValue(0)

    @Slot()
    def start(self) -> None:
        self.launch(False)

    @Slot()
    def start_showcase(self) -> None:
        if self.worker is not None or not self.demo_available:
            return
        self.market.setCurrentIndex(0)
        self.mode.setCurrentIndex(0)
        self.query.setText("headphones")
        self.cards.setValue(1)
        self.reviews.setValue(max(60, self.reviews.value()))
        self.launch(True)

    def launch(self, showcase: bool) -> None:
        if self.worker is not None:
            return
        value = self.query.text().strip()
        if not value:
            self.status.setText("Введите поисковый запрос или URL")
            return
        request = AnalysisRequest(Marketplace(self.market.currentData()), value,
                                  bool(self.mode.currentData()), self.cards.value(),
                                  self.reviews.value(), showcase)
        self.result = None
        self.table.setRowCount(0)
        self.details.clear()
        self.set_busy(True)
        self.status.setText("Запуск анализа…")
        self.worker = AnalysisWorker(self.root, request, self)
        self.worker.progress.connect(self.status.setText)
        self.worker.succeeded.connect(self.show_result)
        self.worker.failed.connect(self.show_error)
        self.worker.finished.connect(self.finished)
        self.worker.start()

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
        self.status.setText(f"Готово: {len(result.cards)} карточек · алгоритм {result.algorithm_version}"
                            if result.cards else "Карточки в синтетическом каталоге не найдены")

    @Slot()
    def show_details(self) -> None:
        row = self.table.currentRow()
        if self.result is not None and 0 <= row < len(self.result.cards):
            self.details.setPlainText(card_details(self.result.cards[row]))
        else:
            self.details.clear()

    @Slot(str)
    def show_error(self, name: str) -> None:
        self.status.setText(f"Ошибка анализа: {name}. Проверьте конфигурацию, запрос и фикстуры.")

    @Slot()
    def finished(self) -> None:
        worker = self.worker
        self.worker = None
        self.set_busy(False)
        if self.result is not None:
            self.progress.setValue(1)
        if worker is not None:
            worker.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.worker is not None:
            self.status.setText("Дождитесь окончания анализа перед закрытием окна")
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
'@
$files['tests/unit/test_desktop_service.py'] = @'
import shutil
from pathlib import Path

import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.ui.service import AnalysisRequest, analyze_request


@pytest.fixture
def desktop_root(config_root: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / "fixtures"
    shutil.copytree(source, config_root / "tests/fixtures")
    return config_root


@pytest.mark.asyncio
@pytest.mark.parametrize(("market", "query"), [(Marketplace.WB, "headphones"), (Marketplace.OZON, "speakers")])
async def test_desktop_collects_both_sources(desktop_root: Path, market: Marketplace, query: str) -> None:
    result = await analyze_request(desktop_root, AnalysisRequest(market, query, False, 1, 10))
    card, = result.cards
    assert card.reviews == 4
    assert card.result.unknown_reviews == 1
    assert [group.sample_size for group in card.result.groups] == [2, 1]
    assert card.result.score is None


@pytest.mark.asyncio
async def test_desktop_showcase(desktop_root: Path) -> None:
    result = await analyze_request(desktop_root, AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60, True))
    card, = result.cards
    assert card.reviews == 60
    assert card.result.score is not None and card.result.score > 80


@pytest.mark.asyncio
async def test_desktop_limits_and_url(desktop_root: Path) -> None:
    with pytest.raises(ValueError):
        await analyze_request(desktop_root, AnalysisRequest(Marketplace.WB, "headphones", False, 0, 1))
    result = await analyze_request(desktop_root, AnalysisRequest(
        Marketplace.OZON, "https://www.ozon.ru/product/demo-speaker-930002/", True, 1, 2,
    ))
    assert result.cards[0].reviews == 2
'@

# Preflight all paths before writing. Preserve all nonempty modified files.
$conflicts = @()
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            $conflicts += $entry.Key
            continue
        }
        $old = [System.IO.File]::ReadAllText($path)
        $oldNorm = ($old -replace '\r\n?', "`n") -replace '\n+\z', ''
        $newNorm = ($entry.Value -replace '\r\n?', "`n") -replace '\n+\z', ''
        if (-not [string]::IsNullOrWhiteSpace($old) -and $oldNorm -cne $newNorm) {
            $conflicts += $entry.Key
        }
    }
}
if ($conflicts.Count -gt 0) {
    throw ('Existing nonempty files differ; no files written: ' + ($conflicts -join ', '))
}
$written = 0
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        $old = [System.IO.File]::ReadAllText($path)
        if (-not [string]::IsNullOrWhiteSpace($old)) {
            Write-Host "UNCHANGED $($entry.Key)"
            continue
        }
    }
    $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path)
    [System.IO.File]::WriteAllText($path, (($entry.Value -replace '\r\n?', "`n") + "`n"), $utf8)
    $written++
    Write-Host "WRITTEN $($entry.Key)"
}
Write-Host "STAGE 6A FILES READY ($written written)"
if (-not $SkipChecks) {
    Push-Location -LiteralPath $Root
    try {
        & $python -m reviewlens doctor
        if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
        & $python -m pytest tests/unit -q
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
        & $python -m ruff check src tests migrations
        if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
        & $python -m reviewlens.ui.app --smoke
        if ($LASTEXITCODE -ne 0) { throw 'GUI construction failed; check PySide6 and local configuration.' }
        Write-Host 'STAGE 6A LOCAL CHECKS OK' -ForegroundColor Green
        Write-Host 'Launch: python -m reviewlens.ui.app'
    } finally { Pop-Location }
}
