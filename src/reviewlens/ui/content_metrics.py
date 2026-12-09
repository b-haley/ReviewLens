"""Compatibility import; new code uses reviewlens.analysis.content_metrics."""
import sys
from importlib import import_module

_module = import_module("reviewlens.analysis.content_metrics")
sys.modules[__name__] = _module
