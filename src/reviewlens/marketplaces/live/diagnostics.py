"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.diagnostics."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.diagnostics")
sys.modules[__name__] = _module
