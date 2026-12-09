"""Contracts for new marketplace adapters; identifiers are namespaced in Domain."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from reviewlens.application.dto import AnalysisReport, AnalysisRequest
from reviewlens.config.schemas import Settings
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import Marketplace


@dataclass(frozen=True, slots=True)
class Capabilities:
    search: bool = True
    product_url: bool = True
    http: bool = False
    dom: bool = False
    interactive: bool = False
    variants: bool = False
    web_http: bool = False
    web_headless: bool = False


@dataclass(frozen=True, slots=True)
class CollectedSample:
    card: Card
    variants: tuple[Variant, ...]
    revisions: tuple[ReviewRevision, ...]
    source: str
    exhausted: bool = False
    chronological_complete: bool = False
    stop_reason: str | None = None
    confirmed_sku: bool = False


class MarketplaceAdapter(Protocol):
    marketplace: Marketplace
    capabilities: Capabilities

    def recognizes(self, value: str) -> bool: ...

    async def collect(self, root: Path, request: AnalysisRequest, settings: Settings,
                      progress: Callable[[str], None]) -> tuple[CollectedSample, ...]: ...


class LegacyAnalysisAdapter(Protocol):
    """Transitional adapter for WB streaming/cache/checkpoint workflow."""
    marketplace: Marketplace
    capabilities: Capabilities

    def recognizes(self, value: str) -> bool: ...

    async def analyze(self, root, request, settings, progress, **kwargs) -> AnalysisReport: ...
