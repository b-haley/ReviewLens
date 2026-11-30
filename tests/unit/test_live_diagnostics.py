"""Offline test of HTTP denial diagnostics and redaction."""
from pathlib import Path

import httpx
import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import AccessDenied
from reviewlens.marketplaces.live.transport import DENIED, LiveConfig, Transport


@pytest.mark.asyncio
async def test_http_diagnostics(config_root: Path):
    cfg = LiveConfig.load(config_root)
    t = Transport(cfg, Marketplace.WB, lambda _: None, root=config_root)
    await t.client.aclose()
    t.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403)))
    try:
        with pytest.raises(AccessDenied):
            await t.get(cfg.wb_detail_url, {"secret": "NEVER_LOG_THIS"})
        with pytest.raises(AccessDenied):
            await t.gate()
        log = (config_root / "var/logs/live-collection.log").read_text(encoding="utf-8")
        assert '"event": "http_response"' in log
        assert '"status": 403' in log
        assert '"event": "server_restriction_latched"' in log
        assert "NEVER_LOG_THIS" not in log
    finally:
        DENIED.clear()
        await t.close()

# ReviewLens stage 10.2 diagnostics applied
