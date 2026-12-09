"""Compatibility import; new code uses reviewlens.presentation.desktop.feedback_dialog."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.feedback_dialog")
sys.modules[__name__] = _module
