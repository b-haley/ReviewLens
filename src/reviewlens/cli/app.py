"""Compatibility import; new code uses reviewlens.presentation.cli.app."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.cli.app")
sys.modules[__name__] = _module
