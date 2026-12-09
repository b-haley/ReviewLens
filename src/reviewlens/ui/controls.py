"""Compatibility import; new code uses reviewlens.presentation.desktop.controls."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.controls")
sys.modules[__name__] = _module
