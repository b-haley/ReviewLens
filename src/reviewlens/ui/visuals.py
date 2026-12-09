"""Compatibility import; new code uses reviewlens.presentation.desktop.visuals."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.visuals")
sys.modules[__name__] = _module
