"""Legacy imports; application code must not import this module."""
from reviewlens.application.analysis_service import analyze_request
from reviewlens.application.dto import AnalysisRequest, CardView, DesktopResult

__all__ = ["AnalysisRequest", "CardView", "DesktopResult", "analyze_request"]
