"""Compatibility import; new code uses reviewlens.presentation.desktop.app."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.desktop.app")
if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
