"""Desktop entry point; original python -m reviewlens.ui.app remains supported."""
import argparse
import asyncio
import sys
from pathlib import Path

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QMessageBox

from reviewlens.collection.marketplaces.wb.transport import LiveConfig
from reviewlens.config.loader import load_settings
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.presentation.desktop.main_window import (
    MainWindow,
    card_details,
    load_capacity,
    score_text,
)
from reviewlens.presentation.desktop.workers import (
    AnalysisWorker,
    DiscoveryWorker,
    MultiDiscoveryWorker,
    ReportWorker,
)
from reviewlens.presentation.runtime import WarmRuntime

__all__ = [
    "AnalysisWorker", "DiscoveryWorker", "MainWindow", "MultiDiscoveryWorker",
    "ReportWorker", "card_details", "load_capacity", "main", "score_text",
]


class StartupWorker(QThread):
    def __init__(self, window):
        super().__init__(window)
        self.root = window.root
        self.runtime = None
        self.error = ""

    def run(self):
        try:
            browser = LiveConfig.load(self.root).browser_enabled
            runtime = WarmRuntime(self.root, load_settings(self.root), live=True,
                                  headless=browser, visible=browser, desktop=True)
            asyncio.run(runtime.start())
            self.runtime = runtime
        except Exception as exc:  # noqa: BLE001 -- startup failure is surfaced in the GUI
            self.error = f"Не удалось подготовить ресурсы: {exc}"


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
    window.startup_worker = StartupWorker(window)
    window.startup_worker.finished.connect(window.startup_finished)
    window.status.setText("Запуск Chromium и загрузка моделей…")
    window.startup_indicator.show()
    window.refresh_queue()
    window.showMaximized()
    window.startup_worker.start()
    try:
        return app.exec()
    finally:
        if window.startup_worker is not None:
            window.startup_worker.wait()
        runtime = window.runtime or (window.startup_worker.runtime if window.startup_worker else None)
        if runtime is not None:
            asyncio.run(runtime.close())


if __name__ == "__main__":
    raise SystemExit(main())
