"""Compatibility import; new code uses reviewlens.application.async_cancel."""
import sys
from importlib import import_module

_module = import_module("reviewlens.application.async_cancel")
sys.modules[__name__] = _module
