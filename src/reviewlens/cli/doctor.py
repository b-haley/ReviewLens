"""Compatibility import; new code uses reviewlens.presentation.cli.doctor."""
import sys
from importlib import import_module

_module = import_module("reviewlens.presentation.cli.doctor")
sys.modules[__name__] = _module
