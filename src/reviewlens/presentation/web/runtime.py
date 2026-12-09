"""Compatibility import for the shared presentation runtime."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("reviewlens.presentation.runtime")
