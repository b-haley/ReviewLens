"""Keep a single Qt application alive throughout the unit-test session."""

import os
from importlib.util import find_spec

import pytest


@pytest.fixture(scope="session", autouse=True)
def _session_qt_application():
    # The core can still be tested in environments without the optional UI group.
    if find_spec("PySide6") is None:
        yield
        return

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
    # Do not call QApplication.shutdown(). Keep the runtime alive until all
    # test widgets have been closed and queued deletions processed.
    from PySide6.QtCore import QCoreApplication, QEvent

    app.closeAllWindows()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    app.quit()
