"""WB adapter bridging established streaming collection to shared analysis engine."""
from urllib.parse import urlsplit

from reviewlens.collection.contracts import Capabilities
from reviewlens.domain.enums import Marketplace


class WildberriesAdapter:
    marketplace = Marketplace.WB
    capabilities = Capabilities(http=True, dom=True, interactive=True, variants=True, web_http=True, web_headless=True)

    def recognizes(self, value):
        url = urlsplit(value)
        return url.scheme == "https" and url.hostname in {"wildberries.ru", "www.wildberries.ru"} and url.netloc in {"wildberries.ru", "www.wildberries.ru"}

    async def analyze(self, root, request, settings, progress, **kwargs):
        if request.live:
            from reviewlens.collection.marketplaces.wb.live_flow import analyze_live
            return await analyze_live(root, request, settings, progress, **kwargs)
        from reviewlens.collection.marketplaces.wb.synthetic import analyze_synthetic
        return await analyze_synthetic(root, request, progress, settings=settings, **kwargs)
