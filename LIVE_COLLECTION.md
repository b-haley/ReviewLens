# ReviewLens: real storefront collection (experimental)

Candidate storefront contracts are not official stable APIs. There are no local permission
flags. Use sources only within applicable access permissions. A manual CAPTCHA is not authorization. Explicit HTTP 401/403/429 or unexpected HTML stops collection;
Playwright is only a fallback for technical contract failures. No stealth, proxies,
identity spoofing, automatic CAPTCHA solving, or fixture substitution.

## Windows usage

```powershell
.\.venv\Scripts\Activate.ps1
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) 'var/browser'
python -m playwright install chromium
python -m reviewlens.cli.live --market wb "<article>" --probe
python -m reviewlens.cli.live --market ozon "<SKU>" --probe
```

Replace the placeholders with actual articles/SKUs. Probe reads one response and does
not write to PostgreSQL. If it succeeds, start the existing migrated database and run
`python -m reviewlens.ui.app`. For a query, select products in the search results.
For a numeric input, choose the marketplace. A direct HTTPS product link selects the
marketplace automatically. Use `config/cache.yaml` (`auto`, `refresh`, `offline`) to
control cache access. Local JSON cache is under `var/cache/live-v1`; normalized reviews,
revisions and coverage are written via existing PostgreSQL repositories.

## Scope and limitations

- WB candidate legacy feedback endpoint is bounded and does not establish full coverage.
- Ozon candidate uses `webListReviews`, `itemId`, `uuid`, and `paging.nextButton`.
- Browser fallback observes only matching allowed JSON responses from normal navigation.
  No arbitrary DOM review parser; if the JSON contract is absent, the task stops.
- Strict per-SKU grouping: only explicitly attributed reviews are saved and scored;
  WB pool ID is retained in the result. Unattributed/other SKU reviews are counted,
  not assigned by guess. No automatic grouping of variants across SKUs yet.
- The cache is per exact input and limit; refresh re-reads available pages and upserts
  revisions. No proven incremental network cursor resume; checkpoints indicate restart.
- A sample of unknown coverage is partial and temporal analysis remains unavailable.
  Reaching the requested limit is not equivalent to exhausting the marketplace pool.
- Browser runs in the collection QThread (standard asyncio loop), DB in a separate
  thread with SelectorEventLoop on Windows. Browser context is temporary; no cookies saved.
  CAPTCHA may be presented up to three times per job in the GUI, including retries;
  only original browser UI is used. Challenge detection is heuristic and not site-validated.
- Queue remains in memory. PostgreSQL schema unchanged. Existing synthetic CLI/tests
  remain usable for regression. The GUI and `reviewlens.cli.live` use live sources only.
- Unit contract samples are invented test payloads. Real network, actual Chromium GUI,
  PostgreSQL integration and Windows PowerShell checks must still be verified.

## Contract references (third-party, not guarantees)

- https://github.com/nesslyme/-wb (WB pool and review field evidence)
- https://github.com/vladthecto/hermes-marketplace-tools/blob/main/SPEC.md (WB detail v4, Ozon widgets)
- https://github.com/SZhukovWork/ozon-mcp/blob/main/src/ozon_mcp/parse.py (Ozon review identity and pagination evidence)
- https://github.com/SZhukovWork/ozon-mcp/blob/main/src/ozon_mcp/client.py (Ozon review path and paging evidence)

No third-party anti-bot circumvention code is included.
