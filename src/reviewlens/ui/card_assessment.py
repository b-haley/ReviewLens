"""Compatibility import; new code uses reviewlens.presentation.desktop.card_assessment."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.card_assessment")
sys.modules[__name__] = _module
