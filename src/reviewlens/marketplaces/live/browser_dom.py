"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.browser_dom."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.browser_dom")
sys.modules[__name__] = _module
