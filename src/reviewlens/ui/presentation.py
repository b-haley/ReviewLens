"""Compatibility import; new code uses reviewlens.presentation.desktop.presentation."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.presentation")
sys.modules[__name__] = _module
