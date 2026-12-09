"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.live_flow."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.live_flow")
sys.modules[__name__] = _module
