"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.dom_pool."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.dom_pool")
if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
