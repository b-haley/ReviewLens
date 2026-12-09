"""Qt workers adapting headless jobs and exports to desktop signals."""

import asyncio
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget

from reviewlens.application.analysis_service import (
    AnalysisService,
    execute_analysis_task,
)
from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.dto import DesktopResult
from reviewlens.application.scheduler import CancellationToken, Cancelled, Task
from reviewlens.collection.marketplaces.wb.contracts import LiveError, Product
from reviewlens.collection.marketplaces.wb.live_flow import discover_live
from reviewlens.presentation.desktop.visuals import NAMES
from reviewlens.reporting.named_export import export_named_report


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
                 challenge_budget: list[int], *, absa_runtime=None, runtime=None) -> None:
        super().__init__(parent)
        self.root = root
        self.task = task
        self.token = token
        self.challenge_budget = challenge_budget
        self.absa_runtime = absa_runtime
        self.runtime = runtime
        self.result: DesktopResult | None = None
        self.error = ""

    def report(self, message: str) -> None:
        self.token.checkpoint()
        self.progress.emit(message)

    def run(self) -> None:
        try:
            self.token.checkpoint()
            async def execute(absa):
                return await execute_analysis_task(
                    AnalysisService(self.root), self.task, self.token, self.report,
                    challenge_budget=self.challenge_budget, absa_runtime=absa,
                )

            operation = self.runtime.execute(execute) if self.runtime else execute(self.absa_runtime)
            self.result = asyncio.run(operation)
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
