"""Compatibility import; new code uses reviewlens.presentation.cli.database."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.cli.database")
sys.modules[__name__] = _module
