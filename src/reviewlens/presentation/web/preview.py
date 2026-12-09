"""Keep a WB reviews tab available between discovery and the queued analysis."""

import asyncio
from concurrent.futures import Future
from dataclasses import replace
from time import perf_counter
from uuid import uuid4

from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.scheduler import CancellationToken
from reviewlens.collection.marketplaces.wb.contracts import ContractError
from reviewlens.collection.marketplaces.wb.dom_pool import (
    analyze_dom_snapshot,
    collect_pool,
    same_product,
)
from reviewlens.collection.marketplaces.wb.transport import LiveConfig
from reviewlens.collection.marketplaces.wb.wb_variants import (
    choose_variant,
    single_variant_product_image,
    variants_on_page,
)


class ProductPreview:
    def __init__(self, runtime, root, market, sku, value, previous):
        self.id = uuid4()
        self.market, self.sku, self.value = market, sku, value
        self.root = root
        self.loop = asyncio.get_running_loop()
        self.token = CancellationToken()
        self.variants = None
        self.product_image = None
        self.message = ""
        self.choice = Future()
        self.task = asyncio.create_task(self._open(runtime, previous))
        self.task.add_done_callback(self._read_failure)

    @staticmethod
    def _read_failure(task):
        if not task.cancelled():
            task.exception()

    async def _open(self, runtime, previous):
        if previous is not None:
            await previous.close()
        self.token.checkpoint()
        return await runtime.execute(
            lambda absa: run_cancellable(self._collect_and_analyze(absa), self.token)
        )

    def _publish(self, variants, product_image):
        self.product_image = product_image
        self.variants = variants

    def _publish_message(self, message):
        self.message = message

    async def _collect_and_analyze(self, absa):
        cfg = LiveConfig.load(self.root).for_server_browser()
        started = None
        last_message = None

        def report(message):
            nonlocal last_message
            self.token.checkpoint()
            if self.choice.done():
                _, _, emit = self.choice.result()
                emit(message)
            elif message != last_message:
                last_message = message
                self.loop.call_soon_threadsafe(self._publish_message, message)

        async def prepare(page, check_access):
            nonlocal started

            def guard():
                self.token.checkpoint()
                check_access()
                if page.is_closed() or not same_product(page.url, self.market, self.sku):
                    raise ContractError("Открыта другая страница. Введите артикул заново.")

            guard()
            variants = await variants_on_page(page, wait_seconds=3)
            product_image = await single_variant_product_image(page, self.sku, variants)
            guard()
            self.loop.call_soon_threadsafe(self._publish, variants, product_image)
            lookup = {variant.sku: variant for variant in variants}
            choice = asyncio.wrap_future(self.choice)
            while not choice.done():
                guard()
                await asyncio.wait((choice,), timeout=0.25)
            task, sku, _ = choice.result()
            guard()
            started = perf_counter()
            if sku is not None or len(variants) > 1:
                report("Wildberries: подтверждение выбранного варианта…")
                await choose_variant(page, sku, guard=guard, timeout=cfg.browser_observe_seconds)
            return lookup.get(sku), task.request.review_limit

        snapshot = await collect_pool(self.root, cfg, self.market, self.sku, self.value, None, report, prepare=prepare)
        task, _, _ = self.choice.result()
        result = await analyze_dom_snapshot(
            self.root, task.request, task.settings, self.market, self.sku, report,
            snapshot, perf_counter() - started, absa_runtime=absa,
        )
        return replace(result, elapsed_seconds=perf_counter() - started)

    async def analyze(self, task, sku, progress):
        self.choice.set_result((task, sku, progress))
        try:
            return await asyncio.shield(self.task)
        finally:
            if not self.task.done():
                await self.close()

    async def close(self):
        self.token.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
