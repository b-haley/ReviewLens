"""Explicit, instance-scoped marketplace registration; no automatic plugin imports."""
from reviewlens.domain.enums import Marketplace


class MarketplaceRegistry:
    def __init__(self, adapters=()):
        self._adapters = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter):
        key = Marketplace(adapter.marketplace)
        if key in self._adapters:
            raise ValueError(f"Marketplace already registered: {key}")
        self._adapters[key] = adapter

    def get(self, marketplace):
        key = Marketplace(marketplace)
        try:
            return self._adapters[key]
        except KeyError:
            raise ValueError(f"Unsupported marketplace: {key}") from None

    def identify(self, value):
        try:
            matches = [a.marketplace for a in self._adapters.values() if a.recognizes(value)]
        except ValueError as exc:
            raise ValueError("Invalid marketplace URL") from exc
        if len(matches) != 1:
            raise ValueError("URL must match exactly one registered marketplace")
        return matches[0]

    def available(self):
        return tuple(self._adapters)


def default_registry():
    from reviewlens.collection.marketplaces.wb.integration import WildberriesAdapter
    return MarketplaceRegistry((WildberriesAdapter(),))
