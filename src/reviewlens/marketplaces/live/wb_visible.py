"""Compatibility import; new code uses reviewlens.collection.marketplaces.wb.wb_visible."""
import sys
from importlib import import_module

_module = import_module("reviewlens.collection.marketplaces.wb.wb_visible")
if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
