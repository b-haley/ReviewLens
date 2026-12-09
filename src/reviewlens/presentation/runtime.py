"""One browser and one set of models for the lifetime of a presentation process."""

import asyncio
import os
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress

from reviewlens.analysis.absa import AbsaRuntime, AbsaService, AbsaUnavailable
from reviewlens.analysis.semantic.embedding_service import (
    WARM_ENCODER,
    EmbeddingService,
)
from reviewlens.analysis.semantic.model_loader import (
    SemanticModelUnavailable,
    load_model,
)
from reviewlens.collection.marketplaces.wb.transport import (
    SERVER_BROWSER,
    SERVER_BROWSER_CONTEXT,
    LiveConfig,
    new_browser_context,
)


class WarmRuntime:
    def __init__(self, root, settings, *, live, headless, visible=False, desktop=False):
        self.root, self.settings = root, settings
        self.live, self.headless = live, headless
        self.visible = visible
        self.desktop = desktop
        if visible and not headless:
            raise ValueError("Visible Chromium requires browser mode")
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ReviewLens resources")
        self.loop = None
        self.stop = None
        self.boot = Future()
        self.worker = None
        self.playwright = None
        self.browser = None
        self.browser_context = None
        self.model_warnings = []
        self.absa = None
        self.encoder = None
        self.absa_ready = False
        self.started = False
        self.closed = False

    async def _prepare(self):
        if self.headless:
            if not LiveConfig.load(self.root).browser_enabled:
                raise RuntimeError("Enable browser_enabled in config/live.yaml")
            from playwright.async_api import async_playwright

            os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(self.root / "var/browser"))
            self.playwright = await async_playwright().start()
            self.browser = await self.playwright.chromium.launch(headless=not self.visible, chromium_sandbox=True, timeout=60000)
            if self.visible:
                self.browser_context = await new_browser_context(self.browser, server=not self.desktop)
                await self.browser_context.new_page()
            print("[ReviewLens] Chromium connected (" + ("visible" if self.visible else "headless") + ")", flush=True)
        if self.live:
            self.absa = AbsaRuntime(self.root)
            # Worker handshake is not enough: actually run one local prediction.
            try:
                await AbsaService(self.root, self.absa).predict(["Проверка модели ReviewLens"], lambda _: None)
            except AbsaUnavailable:
                if not self.desktop:
                    raise
                self.model_warnings.append("ABSA недоступна")
            else:
                self.absa_ready = True
                print("[ReviewLens] ABSA warmup OK", flush=True)
        if self.settings.semantic.enabled:
            try:
                encoder = load_model(self.root, self.settings)
                EmbeddingService(self.root, self.settings, encoder=encoder).vectors(["ReviewLens warmup"])
            except SemanticModelUnavailable:
                if not self.desktop:
                    raise
                self.model_warnings.append("Семантическая модель недоступна")
            else:
                self.encoder = encoder
        self.started = True

    async def _main(self):
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        try:
            await self._prepare()
            self.boot.set_result(None)
            await self.stop.wait()
        finally:
            await self._release()

    def _serve(self):
        try:
            asyncio.run(self._main())
        except BaseException as exc:
            if not self.boot.done():
                self.boot.set_exception(exc)
            else:
                raise

    async def start(self):
        print("[ReviewLens] Starting Chromium / ML resources...", flush=True)
        self.worker = self.executor.submit(self._serve)
        try:
            await asyncio.shield(asyncio.wrap_future(self.boot))
        except BaseException:
            await self.close()
            raise
        print("[ReviewLens] Startup complete", flush=True)

    async def _execute(self, operation):
        browser_token = SERVER_BROWSER.set(self.browser)
        context_token = SERVER_BROWSER_CONTEXT.set(self.browser_context)
        encoder_token = WARM_ENCODER.set((self.root, self.settings, self.encoder) if self.encoder is not None else None)
        try:
            if self.headless and not self.browser.is_connected():
                raise RuntimeError("Chromium disconnected; restart ReviewLens")
            return await operation(self.absa)
        finally:
            WARM_ENCODER.reset(encoder_token)
            SERVER_BROWSER_CONTEXT.reset(context_token)
            SERVER_BROWSER.reset(browser_token)
            # Cancellation or a failed inference may have invalidated the worker pipe.
            if not self.desktop and self.live and self.absa is not None and not self.absa.is_ready:
                self.absa_ready = False
                try:
                    await AbsaService(self.root, self.absa).predict(["Проверка модели ReviewLens"], lambda _: None)
                except Exception:  # noqa: BLE001 -- readiness boundary: leave failed model unavailable
                    print("[ReviewLens Web] ABSA rewarm failed; restart after fixing model", flush=True)
                else:
                    self.absa_ready = True

    async def execute(self, operation):
        if not self.ready:
            raise RuntimeError("ReviewLens runtime not ready")
        future = asyncio.run_coroutine_threadsafe(self._execute(operation), self.loop)
        return await asyncio.wrap_future(future)

    def set_browser_visibility(self, visible):
        if self.browser_context is not None and self.ready:
            asyncio.run_coroutine_threadsafe(self._set_browser_visibility(visible), self.loop)

    async def _set_browser_visibility(self, visible):
        from playwright.async_api import Error as PlaywrightError

        pages = self.browser_context.pages
        if not pages:
            return
        page = pages[-1]
        with suppress(PlaywrightError):
            cdp = await self.browser_context.new_cdp_session(page)
            try:
                window = await cdp.send("Browser.getWindowForTarget")
                await cdp.send("Browser.setWindowBounds", {
                    "windowId": window["windowId"],
                    "bounds": {"windowState": "normal" if visible else "minimized"},
                })
                if visible:
                    await page.bring_to_front()
            finally:
                await cdp.detach()

    @property
    def ready(self):
        return (self.started and not self.closed
                and (self.desktop or not self.live or (self.absa_ready and self.absa is not None and self.absa.is_ready))
                and (not self.headless or (self.browser is not None and self.browser.is_connected())))

    async def _release(self):
        try:
            if self.browser is not None:
                await self.browser.close()
        finally:
            try:
                if self.playwright is not None:
                    await self.playwright.stop()
            finally:
                if self.absa is not None:
                    self.absa.close()
                self.encoder = None
                self.absa_ready = False

    async def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.worker is not None:
                if self.loop is not None and self.loop.is_running():
                    self.loop.call_soon_threadsafe(self.stop.set)
                await asyncio.wrap_future(self.worker)
        finally:
            self.executor.shutdown(wait=True)
