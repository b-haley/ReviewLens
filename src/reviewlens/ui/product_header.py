"""Compatibility import; new code uses reviewlens.presentation.desktop.product_header."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.product_header")
sys.modules[__name__] = _module
