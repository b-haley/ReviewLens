"""Bounded HTTP transport and ordinary, visible browser fallback."""
import asyncio
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import (
    AccessDenied,
    ContractError,
    LiveError,
    RateLimited,
    TemporaryFailure,
)
from reviewlens.marketplaces.live.diagnostics import LiveDiagnostics, safe_url


class LiveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    browser_enabled: bool = True
    source_mode: Literal["auto", "http", "browser"] = "auto"
    min_interval_seconds: float = Field(ge=1, le=60)
    timeout_seconds: int = Field(ge=5, le=120)
    max_retries: int = Field(ge=0, le=2)
    max_captcha_presentations: int = Field(ge=0, le=3)
    captcha_timeout_seconds: int = Field(ge=10, le=300)
    browser_observe_seconds: int = Field(ge=5, le=120)
    max_response_bytes: int = Field(ge=10000, le=32000000)
    wb_search_url: str
    wb_detail_url: str
    wb_reviews_url: str
    wb_params: dict[str, str | int]
    ozon_api_url: str

    @classmethod
    def load(cls, root: Path):
        return cls.model_validate(yaml.safe_load((root / "config/live.yaml").read_text(encoding="utf-8-sig")))



def allowed_url(url: str, market: Marketplace) -> bool:
    parts = urlsplit(url)
    hosts = {"www.wildberries.ru", "wildberries.ru", "search.wb.ru", "card.wb.ru",
             "feedbacks1.wb.ru", "feedbacks2.wb.ru"} if market == Marketplace.WB else {
                 "www.ozon.ru", "ozon.ru"}
    return parts.scheme == "https" and parts.netloc in hosts and not parts.fragment


def classify(status: int) -> None:
    if status in (401, 403, 407, 451, 498) or 300 <= status < 400:
        raise AccessDenied(f"Доступ ограничен или перенаправлен (HTTP {status}); сбор остановлен")
    if status == 429:
        raise RateLimited("HTTP 429: площадка ограничила частоту запросов")
    if status in (404, 405, 410, 501):
        raise ContractError(f"Интерфейс недоступен (HTTP {status})")
    if status >= 500 or status == 408:
        raise TemporaryFailure(f"Временный сбой HTTP {status}")
    if status != 200:
        raise LiveError(f"Неожиданный HTTP {status}")


def retry_after(value: str | None) -> float:
    if not value:
        return 60.0
    try:
        return max(1.0, float(int(value)))
    except ValueError:
        try:
            return max(1.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 60.0


# Shared across jobs in this desktop process, including browser fallback.
COOLDOWN: dict[Marketplace, float] = {}
DENIED: dict[Marketplace, str] = {}


class Transport:
    def __init__(self, cfg: LiveConfig, market: Marketplace, progress: Callable[[str], None],
                 challenge_budget: list[int] | None = None, *, root: Path | None = None):
        self.cfg, self.market, self.progress = cfg, market, progress
        self.root = root
        self.diagnostics = LiveDiagnostics(root, market.value, cfg.source_mode)
        self.trace("transport_initialized")
        self.last = 0.0
        self.budget = challenge_budget if challenge_budget is not None else [0]
        self.client = httpx.AsyncClient(timeout=cfg.timeout_seconds, follow_redirects=False,
                                        trust_env=False, headers={"Accept": "application/json"})

    def trace(self, event: str, **fields):
        self.diagnostics.record(event, **fields)

    def deny(self, status: int, url: str, *, reason: str = "server_response"):
        DENIED[self.market] = f"HTTP {status}, {safe_url(url)}, {reason}"
        self.trace("access_stopped", status=status, url=safe_url(url), reason=reason)

    async def close(self):
        await self.client.aclose()
        self.trace("transport_closed")

    async def wait(self, seconds: float):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.progress("Ожидание источника…")
            await asyncio.sleep(min(0.25, max(0, end - time.monotonic())))

    async def gate(self):
        if self.market in DENIED:
            reason = DENIED[self.market]
            self.trace("server_restriction_latched", reason=reason)
            raise AccessDenied(f"Сбор остановлен после ответа сервера: {reason}. См. var/logs/live-collection.log")
        if COOLDOWN.get(self.market, 0) > time.monotonic():
            self.trace("rate_limit_active", remaining_seconds=round(COOLDOWN[self.market] - time.monotonic(), 1))
            raise RateLimited("Действует пауза после HTTP 429; повторите позже")
        await self.wait(max(0, self.last + self.cfg.min_interval_seconds - time.monotonic()))
        self.last = time.monotonic()

    async def get(self, url: str, params: dict | None = None) -> dict:
        if not allowed_url(url, self.market):
            raise LiveError("Неразрешённый адрес источника")
        for attempt in range(self.cfg.max_retries + 1):
            await self.gate()
            self.progress(f"HTTPX GET {safe_url(url)}")
            started = time.monotonic()
            self.trace("http_request", url=safe_url(url), attempt=attempt + 1)
            try:
                async with self.client.stream("GET", url, params=params) as response:
                    self.trace("http_response", url=safe_url(str(response.url)), status=response.status_code,
                               elapsed_ms=round((time.monotonic() - started) * 1000),
                               content_type=response.headers.get("content-type", "").split(";", 1)[0][:80],
                               redirect_target=safe_url(response.headers.get("location", "")))
                    if response.status_code == 429:
                        COOLDOWN[self.market] = time.monotonic() + retry_after(response.headers.get("Retry-After"))
                    if response.status_code in (401, 403, 407, 451, 498) or 300 <= response.status_code < 400:
                        self.deny(response.status_code, str(response.url))
                    self.progress(f"HTTPX {response.status_code} {urlsplit(url).netloc}{urlsplit(url).path}")
                    classify(response.status_code)
                    content_type = response.headers.get("content-type", "").lower()
                    if "json" not in content_type:
                        # Unexpected HTML may be an access challenge; do not switch transport.
                        self.deny(response.status_code, str(response.url), reason="unexpected_content_type")
                        raise AccessDenied("Вместо JSON получен ответ другого формата; см. журнал")
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > self.cfg.max_response_bytes:
                            raise LiveError("Ответ превышает безопасный размер")
                    data = json.loads(chunks)
                    if not isinstance(data, dict):
                        raise ContractError("Ожидался JSON-объект")
                    self.trace("http_json_parsed", bytes=len(chunks), root_keys=len(data))
                    return data
            except (httpx.TransportError, TemporaryFailure) as exc:
                self.trace("http_temporary_failure", error=type(exc).__name__, attempt=attempt + 1)
                if attempt == self.cfg.max_retries:
                    raise TemporaryFailure("Источник временно недоступен") from exc
                await self.wait(2 ** attempt)
            except ValueError as exc:
                self.trace("http_invalid_json", error=type(exc).__name__)
                raise ContractError("Некорректный JSON") from exc
            except LiveError as exc:
                self.trace("http_stopped", error=type(exc).__name__)
                raise
        raise TemporaryFailure("Исчерпаны повторы")

    async def diagnose_rejected_page(self, page, seconds: float) -> None:
        """Keep the existing page visible briefly; do not navigate or extract reviews."""
        from playwright.async_api import Error as PlaywrightError

        deadline = time.monotonic() + max(0.0, min(seconds, 20.0))
        previous = None
        self.trace("rejected_page_diagnostics_started", hold_seconds=min(seconds, 20.0))
        self.progress("HTTP 498: сбор остановлен. Окно оставлено для диагностики, до 20 секунд.")
        try:
            if not page.is_closed():
                await asyncio.wait_for(page.bring_to_front(), timeout=2)
            while not page.is_closed():
                if not allowed_url(page.url, self.market):
                    self.trace("rejected_page_left_site", url=safe_url(page.url))
                    break
                # Record only coarse indicators, never the title, body, tokens or HTML.
                state = await asyncio.wait_for(page.evaluate("""() => {
                    const title = (document.title || '').toLowerCase();
                    const body = document.body;
                    const text = (body?.innerText || '').slice(0, 4000).toLowerCase();
                    const captcha = /captcha|капча|введите код с картинки|подтвердите, что вы человек|verify you are human/.test(title + ' ' + text);
                    const denied = /access denied|forbidden|доступ ограничен|подозрительн|заблокирован/.test(title + ' ' + text);
                    const frame = [...document.querySelectorAll('iframe')].some(f =>
                        /captcha/i.test(f.getAttribute('src') || '') && f.getClientRects().length > 0);
                    return {ready_state: document.readyState, title_present: !!title,
                        body_present: !!body, visible_text_present: !!text.trim(),
                        verification_marker: captcha || frame, denial_marker: denied};
                }"""), timeout=2)
                snapshot = {"url": safe_url(page.url), "ready_state": state.get("ready_state")
                            if state.get("ready_state") in ("loading", "interactive", "complete") else "unknown"}
                for field in ("title_present", "body_present", "visible_text_present", "verification_marker", "denial_marker"):
                    snapshot[field] = state.get(field) is True
                if snapshot != previous:
                    self.trace("rejected_page_state", **snapshot)
                    previous = snapshot
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(1.0, remaining))
        except (PlaywrightError, TimeoutError) as exc:
            self.trace("rejected_page_diagnostics_error", error=type(exc).__name__)
        finally:
            self.trace("rejected_page_diagnostics_finished", page_closed=page.is_closed())

    async def observe_document_recovery(self, page, seconds: float, latest_document: Callable):
        """Observe site-initiated navigation only; no reload or challenge manipulation."""
        deadline = time.monotonic() + min(seconds, 20.0)
        self.trace("browser_document_pending", status=498)
        self.progress("HTTP 498: ожидание итогового ответа страницы (до 20 секунд).")
        while not page.is_closed():
            if not allowed_url(page.url, self.market):
                break
            response = latest_document()
            if response is not None:
                self.trace("browser_document_recovered", status=200, url=safe_url(response.url))
                self.progress("Playwright: итоговый документ HTTP 200")
                return response
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.25, remaining))
        self.trace("browser_document_recovery_failed", status=498)
        return None

    async def browser(self, page_url: str, match: Callable[[str], bool], *, dom=None, dom_fallback=None) -> dict:
        """Observe normal page responses; no replay, stealth, proxy or challenge solving."""
        if not self.cfg.browser_enabled or not allowed_url(page_url, self.market):
            raise ContractError("Браузерный источник отключён или адрес не разрешён")
        await self.gate()
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright

        self.trace("browser_launch", url=safe_url(page_url))
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(headless=False)
            except PlaywrightError as exc:
                self.trace("browser_launch_failed", error=type(exc).__name__)
                if "Executable doesn't exist" in str(exc):
                    raise LiveError("Chromium отсутствует. Установите браузер Playwright в var/browser.") from exc
                raise LiveError("Не удалось запустить Chromium; см. журнал.") from exc
            counts = {"allowed_responses": 0, "matched_responses": 0, "document_responses": 0}
            try:
                context = await browser.new_context()
                page = await context.new_page()
                responses = []
                restricted = []
                main_documents = []

                def observe(response):
                    if not allowed_url(response.url, self.market):
                        return
                    counts["allowed_responses"] += 1
                    matched = match(response.url)
                    document = response.request.resource_type == "document"
                    if matched:
                        counts["matched_responses"] += 1
                    if document:
                        counts["document_responses"] += 1
                        if response.frame == page.main_frame:
                            main_documents.append(response)
                            if response.status == 200:
                                responses.clear()
                    if (matched or document or response.status in (401, 403, 429, 451, 498)
                            or (counts["allowed_responses"] <= 100 and response.request.resource_type in ("fetch", "xhr"))):
                        self.trace("browser_response", url=safe_url(response.url), status=response.status,
                                   matched=matched, resource_type=response.request.resource_type,
                                   content_type=response.headers.get("content-type", "").split(";", 1)[0][:80])
                    if response.status == 429 or (response.status in (401, 403, 451, 498)
                                                  and (match(response.url) or response.request.resource_type == "document")):
                        restricted.append(response)
                    elif match(response.url) and response.status == 200 and len(responses) < 20:
                        responses.append(response)

                def request_failed(request):
                    if allowed_url(request.url, self.market):
                        self.trace("browser_request_failed", url=safe_url(request.url),
                                   resource_type=request.resource_type)

                page.on("response", observe)
                page.on("requestfailed", request_failed)
                started = time.monotonic()
                self.progress(f"Playwright: {urlsplit(page_url).netloc}{urlsplit(page_url).path}")
                nav = await page.goto(page_url, wait_until="domcontentloaded", timeout=self.cfg.timeout_seconds * 1000)
                if nav is not None:
                    self.trace("browser_navigation_finished", url=safe_url(nav.url), status=nav.status,
                               elapsed_ms=round((time.monotonic() - started) * 1000))
                    self.progress(f"Playwright document HTTP {nav.status}")
                    if nav.status == 498:
                        initial = nav
                        if self.market == Marketplace.WB and same_document(nav.url, page_url):
                            def latest_document():
                                # Only the initial main document is provisional. Other refusals remain fatal.
                                for response in restricted:
                                    if response is not initial and response.request != initial.request:
                                        if response.status == 429:
                                            COOLDOWN[self.market] = time.monotonic() + retry_after(response.headers.get("retry-after"))
                                        else:
                                            self.deny(response.status, response.url)
                                        classify(response.status)
                                if not main_documents:
                                    return None
                                last = main_documents[-1]
                                if (last.status == 200 and same_document(last.url, page_url)
                                        and same_document(page.url, page_url)):
                                    return last
                                return None

                            nav = await self.observe_document_recovery(page, self.cfg.browser_observe_seconds, latest_document)
                        else:
                            await self.diagnose_rejected_page(page, self.cfg.browser_observe_seconds)
                            nav = None
                        if nav is None:
                            self.deny(498, initial.url, reason="browser_document_rejected")
                            raise AccessDenied("HTTP 498: итоговый доступ к странице не подтверждён; см. журнал")
                        restricted[:] = [r for r in restricted if r is not initial and r.request != initial.request]
                if nav is not None and nav.status != 200:
                    if nav.status == 429:
                        COOLDOWN[self.market] = time.monotonic() + retry_after(nav.headers.get("retry-after"))
                    if nav.status in (401, 403, 407, 451):
                        self.deny(nav.status, nav.url)
                    if nav.status == 403 and self.market == Marketplace.OZON:
                        self.progress(
                            "Ozon HTTP 403: diagnostic window (30 seconds)"
                        )
                        await asyncio.sleep(30)
                    classify(nav.status)
                deadline = time.monotonic() + self.cfg.browser_observe_seconds
                challenge_active = False
                challenge_deadline = 0.0
                last_progress = -float("inf")
                while time.monotonic() < deadline or challenge_active:
                    if time.monotonic() - last_progress >= 5:
                        self.progress("Playwright: ожидание данных страницы…")
                        last_progress = time.monotonic()
                    if restricted:
                        response = restricted[0]
                        if response.status == 429:
                            COOLDOWN[self.market] = time.monotonic() + retry_after(response.headers.get("retry-after"))
                        if response.status in (401, 403, 451, 498):
                            self.deny(response.status, response.url)
                        classify(response.status)
                    if not allowed_url(page.url, self.market):
                        raise AccessDenied("Переход за пределы разрешённого сайта")
                    # Only explicit human-verification markers, not generic anti-bot denial pages.
                    title = (await page.title()).casefold()
                    challenge = ("captcha" in title or "проверка безопасности" in title
                                 or await page.locator('iframe[src*="captcha"]:visible').count() > 0)
                    if challenge and not challenge_active:
                        if self.budget[0] >= self.cfg.max_captcha_presentations:
                            raise AccessDenied("Лимит предъявлений CAPTCHA исчерпан")
                        self.budget[0] += 1
                        self.trace("captcha_presented", number=self.budget[0])
                        challenge_active = True
                        challenge_deadline = time.monotonic() + self.cfg.captcha_timeout_seconds
                        await page.bring_to_front()
                    if challenge_active:
                        self.progress(f"Решите CAPTCHA в Chromium ({self.budget[0]}/{self.cfg.max_captcha_presentations}); либо отмените задачу")
                        if time.monotonic() >= challenge_deadline:
                            raise AccessDenied("Время ожидания CAPTCHA истекло")
                        if not challenge:
                            challenge_active = False
                            self.trace("captcha_marker_cleared")
                            deadline = time.monotonic() + self.cfg.browser_observe_seconds
                        await asyncio.sleep(0.5)
                        continue
                    while responses:
                        response = responses.pop(0)
                        if "json" not in response.headers.get("content-type", "").lower():
                            continue
                        raw = await asyncio.wait_for(response.body(), timeout=self.cfg.timeout_seconds)
                        if len(raw) > self.cfg.max_response_bytes:
                            raise LiveError("Ответ браузера превышает безопасный размер")
                        try:
                            data = json.loads(raw)
                        except ValueError:
                            continue
                        if isinstance(data, dict):
                            self.trace("browser_json_parsed", url=safe_url(response.url), bytes=len(raw), root_keys=len(data))
                            return data
                    if dom is not None:
                        candidate = await dom(page)
                        if candidate is not None:
                            self.trace("browser_dom_parsed", url=safe_url(page.url))
                            self.progress("Playwright: данные обычной страницы")
                            return candidate
                    await asyncio.sleep(0.5)
                self.trace("browser_contract_timeout", matched_responses=counts["matched_responses"],
                           document_responses=counts["document_responses"], dom_available=dom is not None)
                # Only read the already-rendered successful document. Never initiate requests here.
                if (dom_fallback is not None and not restricted and not challenge_active
                        and not page.is_closed() and main_documents and main_documents[-1].status == 200
                        and same_document(main_documents[-1].url, page_url)
                        and allowed_url(page.url, self.market)):
                    message = await dom_fallback(page)
                    if isinstance(message, dict):
                        return message
                    if message:
                        raise ContractError(message)
                raise ContractError("Браузер не получил проверяемые данные; контракт страницы требует проверки")
            except Exception as exc:
                self.trace("browser_stopped", error=type(exc).__name__)
                raise
            finally:
                self.trace("browser_finished", **counts)
                await browser.close()


def same_document(url: str, target: str) -> bool:
    a, b = urlsplit(url), urlsplit(target)
    return (a.scheme, a.netloc, a.path, parse_qs(a.query, keep_blank_values=True)) == (
        b.scheme, b.netloc, b.path, parse_qs(b.query, keep_blank_values=True))


def same_api(url: str, target: str, params: dict | None = None) -> bool:
    a, b = urlsplit(url), urlsplit(target)
    if a.path != b.path or a.netloc != b.netloc:
        return False
    actual = parse_qs(a.query)
    return all(str(v) in actual.get(k, []) for k, v in (params or {}).items())

# ReviewLens stage 10.1 patch applied

# ReviewLens stage 10.2 diagnostics applied

# ReviewLens 10.4: rejected-page diagnostics

# ReviewLens 10.5: observe final main document

# ReviewLens 10.6: visible WB review observations

# ReviewLens stage 10.7
