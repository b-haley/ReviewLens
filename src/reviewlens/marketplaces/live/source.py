"""Per-operation HTTP-first collection with bounded, explicit fallback."""
from collections.abc import Callable
from urllib.parse import parse_qs, urlencode, urlsplit

from pydantic import ValidationError

from reviewlens.domain.enums import Marketplace
from reviewlens.domain.value_objects import utc_now
from reviewlens.marketplaces.live.browser_dom import wb_detail_dom, wb_review_dom
from reviewlens.marketplaces.live.contracts import (
    Batch,
    ContractError,
    LiveError,
    Product,
    RawReview,
    ReviewPage,
    ozon_product,
    ozon_reviews,
    ozon_search,
    product_path,
    safe_next,
    wb_feedback_path,
    wb_products,
    wb_reviews,
)
from reviewlens.marketplaces.live.transport import Transport, same_api
from reviewlens.marketplaces.live.wb_visible import capture_visible_page, save_snapshot


class Storefront:
    def __init__(self, transport: Transport):
        self.t = transport
        self.cfg = transport.cfg
        self.market = transport.market
        self.transports: set[str] = set()

    async def operation(self, url: str, params: dict, page: str, parser: Callable):
        self.transports.clear()
        self.t.trace("source_operation", parser=parser.__name__)
        if self.cfg.source_mode == "browser":
            data = await self.t.browser(page, lambda candidate: same_api(candidate, url, params))
            result = parser(data)
            self.transports.add("playwright")
            return result
        try:
            data = await self.t.get(url, params)
            result = parser(data)
            self.transports.add("httpx")
            return result
        except (ContractError, ValidationError, KeyError, TypeError, ValueError, OverflowError) as exc:
            # Never catch AccessDenied, RateLimited or TemporaryFailure here.
            if not self.cfg.browser_enabled or self.cfg.source_mode == "http":
                raise ContractError("Контракт HTTP API не подтверждён") from exc
            self.t.trace("contract_fallback", parser=parser.__name__, error=type(exc).__name__)
            self.t.progress("Контракт API несовместим; проверка обычной страницы Playwright…")
        data = await self.t.browser(page, lambda candidate: same_api(candidate, url, params))
        try:
            result = parser(data)
        except (ValidationError, KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ContractError("Контракт браузерного JSON не подтверждён") from exc
        self.transports.add("playwright")
        return result

    async def discover(self, sku: int | None, value: str, limit: int, max_pages: int) -> tuple[Product, ...]:
        self.t.trace("discover", sku=sku, limit=limit)
        if sku is not None:
            return (await self.detail(sku, value),)
        found: dict[int, Product] = {}
        # Only known result widgets; never continue through repeated pages.
        for page_no in range(1, max_pages + 1):
            if self.market == Marketplace.WB:
                params = self.cfg.wb_params | {"query": value, "page": page_no, "resultset": "catalog", "sort": "popular"}
                page_url = "https://www.wildberries.ru/catalog/0/search.aspx?" + urlencode({"search": value, "page": page_no})
                items = await self.operation(self.cfg.wb_search_url, params, page_url, wb_products)
            else:
                path = "/search/?" + urlencode({"text": value, "page": page_no})
                items = await self.operation(self.cfg.ozon_api_url, {"url": path},
                                             "https://www.ozon.ru" + path, ozon_search)
            new = [item for item in items if item.sku not in found]
            for item in new:
                found[item.sku] = item
            if len(found) >= limit or not new:
                break
        return tuple(list(found.values())[:limit])

    async def detail(self, sku: int, path: str) -> Product:
        self.t.trace("product_detail", sku=sku)
        if self.market == Marketplace.WB:
            hint = wb_feedback_path(path, sku)
            # A supplied feedback URL is an independent public-page route, chosen
            # before any HTTP API request. It is not proof of pool membership.
            if hint is not None and self.cfg.browser_enabled and self.cfg.source_mode in ("auto", "browser"):
                self.t.trace("direct_feedback_route", sku=sku)
                self.transports.clear()
                return Product(marketplace=self.market, sku=sku, title=f"Wildberries {sku}",
                               path=product_path(self.market, sku), feedback_path=hint)
            if self.cfg.source_mode == "browser":
                page_url = "https://www.wildberries.ru" + product_path(self.market, sku)
                data = await self.t.browser(
                    page_url,
                    lambda candidate: same_api(candidate, self.cfg.wb_detail_url, {"nm": sku}),
                    dom=lambda page: wb_detail_dom(page, sku, hint),
                )
                items = wb_products(data)
                match = next((p for p in items if p.sku == sku), None)
                if match is None:
                    raise ContractError("WB: артикул карточки не подтверждён")
                if (hint is not None and match.pool is not None
                        and int(parse_qs(urlsplit(hint).query)["imtId"][0]) != match.pool):
                    raise ContractError("WB: imtId ссылки не совпадает с карточкой")
                self.transports = {"playwright"}
                return match.model_copy(update={"feedback_path": hint or match.feedback_path})
            items = await self.operation(self.cfg.wb_detail_url, self.cfg.wb_params | {"nm": sku},
                                         "https://www.wildberries.ru" + product_path(self.market, sku), wb_products)
            match = next((p for p in items if p.sku == sku), None)
            if match is None or match.pool is None:
                raise ContractError("WB: артикул или imtId не подтверждён")
            if hint is not None and int(parse_qs(urlsplit(hint).query)["imtId"][0]) != match.pool:
                raise ContractError("WB: imtId ссылки не совпадает с карточкой")
            return match.model_copy(update={"feedback_path": hint})
        return await self.operation(self.cfg.ozon_api_url, {"url": path},
                                    "https://www.ozon.ru" + path,
                                    lambda data: ozon_product(data, sku, path))

    async def page(self, product: Product, next_path: str | None) -> ReviewPage:
        self.t.trace("review_page", sku=product.sku, pool=product.pool, continuation=next_path is not None)
        if self.market == Marketplace.WB:
            direct = product.feedback_path is not None
            if self.cfg.source_mode == "browser" or (direct and self.cfg.browser_enabled and self.cfg.source_mode == "auto"):
                hint = wb_feedback_path(product.feedback_path or "", product.sku)
                if hint is None and product.pool is not None:
                    hint = f"/catalog/{product.sku}/feedbacks?imtId={product.pool}"
                if hint is None:
                    raise ContractError("WB: не найден адрес отзывов; укажите прямую ссылку с imtId")
                pool = int(parse_qs(urlsplit(hint).query)["imtId"][0])
                if product.pool is not None and product.pool != pool:
                    raise ContractError("WB: imtId ссылки не совпадает с карточкой")
                target = self.cfg.wb_reviews_url.format(pool=pool)

                async def visible_fallback(page):
                    snapshot = await capture_visible_page(page, product.sku)
                    if snapshot is None:
                        self.t.trace("wb_visible_reviews_missing", sku=product.sku)
                        return None
                    count = snapshot["count"]
                    self.t.trace("wb_visible_reviews_observed", sku=product.sku, count=count,
                                 text_count=snapshot["text_count"], attribution_confirmed=False)
                    message = f"WB: найдено {count} видимых отзывов, но их ID и SKU не подтверждены."
                    if self.t.root is not None:
                        path = save_snapshot(self.t.root, snapshot)
                        message += f" Выборка сохранена: var/diagnostics/wb-visible/{path.name}."
                    return message + " Score артикула не рассчитан."

                data = await self.t.browser(
                    "https://www.wildberries.ru" + hint,
                    lambda candidate: same_api(candidate, target),
                    dom=lambda page: wb_review_dom(page, product.sku),
                    dom_fallback=visible_fallback,
                )
                result = wb_reviews(data)
                self.transports = {"playwright"}
                return result
            if product.pool is None:
                raise ContractError("WB: неизвестный imtId")
            return await self.operation(self.cfg.wb_reviews_url.format(pool=product.pool), {},
                                        f"https://www.wildberries.ru/catalog/{product.sku}/feedbacks?imtId={product.pool}", wb_reviews)
        path = next_path or product.path.rstrip("/") + "/reviews/?reviewsVariantMode=1"
        safe_next(path, product.sku)
        return await self.operation(self.cfg.ozon_api_url, {"url": path},
                                    "https://www.ozon.ru" + path, lambda data: ozon_reviews(data, path))

    async def collect(self, product: Product, limit: int, max_pages: int, save: Callable) -> Batch:
        seen: dict[str, RawReview] = {}
        cursors: set[str] = set()
        next_path = None
        modes: set[str] = set()
        reason = "page_limit"
        exhausted = False
        def snapshot() -> Batch:
            own = tuple(sorted((r for r in seen.values() if r.sku == product.sku),
                               key=lambda r: (r.published_at, r.id), reverse=True))
            return Batch(product=product, reviews=own[:limit], transport="+".join(sorted(modes)) or "none",
                         collected_at=utc_now(), exhausted=exhausted,
                         stop_reason=reason, unattributed=sum(r.sku is None for r in seen.values()),
                         other_sku=sum(r.sku is not None and r.sku != product.sku for r in seen.values()),
                         captcha_presentations=self.t.budget[0])
        try:
            for index in range(max_pages):
                self.t.progress(f"Сбор отзывов: страница {index + 1}…")
                page = await self.page(product, next_path)
                self.t.trace("review_page_parsed", sku=product.sku, page=index + 1, count=len(page.reviews))
                modes.update(self.transports)
                before = len(seen)
                for review in page.reviews:
                    old = seen.get(review.id)
                    if old is not None and old != review:
                        raise ContractError("Противоречивый дубликат отзыва")
                    seen[review.id] = review
                if index > 0 and len(seen) == before:
                    reason = "repeated_page"
                    break
                own = sum(r.sku == product.sku for r in seen.values())
                if own >= limit:
                    reason = "requested_limit"
                    break
                if not page.next_path:
                    # No trustworthy full-coverage indicator on these candidate endpoints.
                    reason = "source_coverage_unknown"
                    exhausted = page.exhausted
                    break
                if page.next_path in cursors:
                    reason = "repeated_cursor"
                    break
                cursors.add(page.next_path)
                next_path = page.next_path
                reason = "collecting"
                await save(snapshot())
            if reason == "collecting":
                reason = "page_limit"
        except LiveError as exc:
            if not seen:
                raise
            reason = type(exc).__name__
            await save(snapshot())
            return snapshot()
        final = snapshot()
        await save(final)
        return final

# ReviewLens stage 10.1 patch applied

# ReviewLens stage 10.2 diagnostics applied

# ReviewLens 10.6: visible WB review observations
