"""Compatibility import; new code uses reviewlens.presentation.desktop.variant_picker."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.variant_picker")
sys.modules[__name__] = _module
