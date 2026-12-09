"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.observations."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.observations")
sys.modules[__name__] = _module
