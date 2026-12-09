"""Single-user Web adapter for ReviewLens."""

import asyncio
import hmac
import os
from contextlib import asynccontextmanager, suppress
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from reviewlens.application.analysis_service import (
    AnalysisService,
    execute_analysis_task,
)
from reviewlens.application.async_cancel import run_cancellable
from reviewlens.application.dto import AnalysisRequest
from reviewlens.application.scheduler import TERMINAL, TaskQueue
from reviewlens.application.serialization import public_data
from reviewlens.collection.marketplaces.wb.contracts import (
    LiveError,
    RateLimited,
    parse_input,
)
from reviewlens.collection.marketplaces.wb.observations import IMAGE_DOMAINS, safe_image
from reviewlens.collection.marketplaces.wb.transport import http_498_timer
from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import CacheMode, Marketplace
from reviewlens.presentation.web.dashboard import dashboard
from reviewlens.presentation.web.preview import ProductPreview
from reviewlens.presentation.web.reviews import (
    build_feedback,
    can_correct,
    feedback_sections,
    review_row,
    reviews_for_metric,
)
from reviewlens.presentation.web.runtime import WarmRuntime
from reviewlens.reporting.builder import build_report
from reviewlens.reporting.html import render_html
from reviewlens.reporting.labels import FEATURE_NAMES
from reviewlens.reporting.xlsx import write_report_xlsx
from reviewlens.storage.review_feedback import save_review_feedback_blocking

STATIC = Path(__file__).with_name('static')
NOTICE = 'Оценка отражает выраженность паттернов, а не доказательство накрутки.'
IMAGE_SOURCES = " ".join(f"https://{host} https://*.{host}" for host in IMAGE_DOMAINS)


class ProductInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    marketplace: str = Field(pattern=r'^[a-z][a-z0-9_-]{0,62}$')
    value: str = Field(min_length=1, max_length=1024)


class Submission(ProductInput):
    live: bool = False
    interactive: bool = False  # legacy clients: explicitly rejected
    collection_mode: str | None = Field(default=None, pattern=r"^(http|headless|saved)$")
    card_limit: int = Field(default=1, ge=1, le=5)
    review_limit: int = Field(default=100, ge=1, le=500)
    preview_id: UUID | None = None
    variant_sku: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")


class FeedbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    labels: dict[str, str | bool] = Field(max_length=6)


def collection_error(exc):
    if isinstance(exc, LiveError):
        return str(exc)
    return type(exc).__name__


class WebJobs:
    """One API-loop owner; analysis runs off-loop in a single worker thread."""

    def __init__(self, analysis, settings, runtime):
        self.analysis = analysis
        self.settings = settings
        self.runtime = runtime
        self.queue = TaskQueue(3)
        self.messages = {}
        self.worker = None
        self.closing = False
        self.preview = None
        self.queued_previews = {}
        self.feedback = {}

    def submit(self, request, preview=None, variant_sku=None):
        if not self.runtime.ready:
            raise HTTPException(503, "Серверные ресурсы не готовы")
        if self.closing or len(self.queue.tasks) >= 12 or not self.queue.has_capacity:
            raise HTTPException(429, 'Очередь или история заполнена; очистите завершённые задачи.')
        task = self.queue.submit(request, self.settings)
        self.messages[task.run.id] = []
        if preview is not None:
            self.queued_previews[task.run.id] = (preview, variant_sku)
            self.preview = None
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self.drain())
        return self.describe(task.run.id)

    def lookup(self, run_id):
        try:
            return self.queue.get(run_id)
        except KeyError:
            raise HTTPException(404, 'Задача не найдена') from None

    def describe(self, run_id):
        task = self.lookup(run_id)
        return {**public_data(task.run), 'marketplace': task.request.marketplace.value,
                'live': task.request.live, 'message': task.message,
                'input': task.request.value, 'collection_mode': task.request.source_mode or 'demo',
                'events': list(self.messages[run_id]), 'has_result': task.result is not None}

    def record(self, run_id, message):
        events = self.messages.get(run_id)
        if events is not None:
            events.append(str(message)[:500])
            del events[:-60]

    async def drain(self):
        loop = asyncio.get_running_loop()
        while not self.closing:
            started = self.queue.start_next()
            if started is None:
                return
            task, token = started
            run_id = task.run.id
            prepared = self.queued_previews.pop(run_id, None)

            def progress(message, run_id=run_id, token=token):
                token.checkpoint()
                loop.call_soon_threadsafe(self.record, run_id, message)

            async def execute(absa, task=task, token=token, progress=progress):
                return await execute_analysis_task(self.analysis, task, token, progress, absa_runtime=absa)

            try:
                if prepared is None:
                    result = await self.runtime.execute(execute)
                else:
                    preview, sku = prepared
                    result = await run_cancellable(preview.analyze(task, sku, progress), token)
                # Validate public serialization before marking the task completed.
                public_data(result)
                self.queue.finish(run_id, result=result)
            except Exception as exc:  # noqa: BLE001 -- job boundary: convert failures to terminal task state
                message = collection_error(exc)
                self.record(run_id, message)
                self.queue.finish(run_id, error=message)
            finally:
                if prepared is not None:
                    await prepared[0].close()

    async def cancel(self, run_id):
        self.queue.cancel(run_id)
        if (prepared := self.queued_previews.pop(run_id, None)) is not None:
            await prepared[0].close()

    def clear(self):
        self.queue.clear_finished()
        self.messages = {t.run.id: self.messages[t.run.id] for t in self.queue.tasks}
        self.feedback = {key: status for key, status in self.feedback.items() if key[0] in self.messages}

    async def close(self):
        self.closing = True
        if self.preview is not None:
            await self.preview.close()
        for task in self.queue.tasks:
            if task.run.status not in TERMINAL:
                await self.cancel(task.run.id)
        if self.worker is not None:
            with suppress(asyncio.CancelledError):
                await self.worker


def create_app(root: Path | None = None, *, analysis=None, settings=None,
               password: str | None = None, hosts: tuple[str, ...] | None = None,
               allow_live: bool | None = None,
               allow_headless: bool | None = None, runtime=None) -> FastAPI:
    project = (root or Path.cwd()).resolve()
    password = os.environ.get('REVIEWLENS_WEB_PASSWORD', '') if password is None else password
    server = os.environ.get('REVIEWLENS_WEB_SERVER') == '1'
    if server and len(password) < 24:
        raise RuntimeError('Server mode requires REVIEWLENS_WEB_PASSWORD (at least 24 characters).')
    hosts = hosts or tuple(os.environ.get('REVIEWLENS_WEB_HOSTS', 'localhost,127.0.0.1').split(','))
    if not password and (server or set(hosts) - {'localhost', '127.0.0.1', 'testserver'}):
        raise RuntimeError('Non-local hosts require authentication.')
    if '*' in hosts or any('*' in host for host in hosts):
        raise RuntimeError('Wildcard hosts are not supported.')
    allow_live = os.environ.get('REVIEWLENS_WEB_LIVE', '0') == '1' if allow_live is None else allow_live
    allow_headless = (os.environ.get('REVIEWLENS_WEB_HEADLESS', '1') == '1'
                      if allow_headless is None else allow_headless)
    allow_headless = allow_live and allow_headless
    allow_saved = allow_live and not server and not (set(hosts) - {"localhost", "127.0.0.1", "testserver"})
    visible = allow_headless and os.environ.get("REVIEWLENS_WEB_VISIBLE", "1") == "1"
    service = analysis if analysis is not None else AnalysisService(project)
    configuration = settings if settings is not None else load_settings(project)
    runtime = runtime if runtime is not None else WarmRuntime(project, configuration, live=allow_live, headless=allow_headless, visible=visible)
    jobs = WebJobs(service, configuration, runtime)
    basic = HTTPBasic(auto_error=False)

    @asynccontextmanager
    async def lifespan(_app):
        await runtime.start()
        try:
            yield
        finally:
            try:
                await jobs.close()
            finally:
                await runtime.close()

    app = FastAPI(title='ReviewLens Web', lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))

    @app.middleware('http')
    async def security(request: Request, call_next):
        if request.method == 'POST':
            length = request.headers.get('content-length', '')
            if not length.isascii() or not length.isdecimal() or len(length) > 5 or int(length) > 4096:
                return JSONResponse({'detail': 'Invalid request size'}, status_code=413)
            if request.headers.get('x-reviewlens-client') != 'web':
                return JSONResponse({'detail': 'Missing client header'}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = (
            f"default-src 'self'; img-src 'self' {IMAGE_SOURCES}; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    async def authorize(credentials: Annotated[HTTPBasicCredentials | None, Depends(basic)]):
        if password and (credentials is None or not hmac.compare_digest(
            credentials.username.encode(), b'reviewlens') or not hmac.compare_digest(
            credentials.password.encode(), password.encode())):
            raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Basic realm="ReviewLens"'})

    auth = [Depends(authorize)]
    app.mount('/static', StaticFiles(directory=STATIC), name='static')

    @app.get('/', dependencies=auth, include_in_schema=False)
    async def index():
        return FileResponse(STATIC / 'index.html')

    @app.get('/healthz')
    async def health():
        return JSONResponse({'status': 'ok' if runtime.ready else 'not_ready'},
                            status_code=200 if runtime.ready else 503)

    @app.get('/api/v1/runtime', dependencies=auth)
    async def resources():
        return {'ready': runtime.ready,
                'browser_mode': ('visible' if visible else 'headless') if allow_headless else 'disabled',
                'browser_connected': bool(allow_headless and getattr(runtime, 'browser', None) is not None
                                          and runtime.browser.is_connected()),
                'absa_ready': bool(getattr(runtime, 'absa_ready', False)),
                'semantic_ready': getattr(runtime, 'encoder', None) is not None,
                'semantic_enabled': configuration.semantic.enabled,
                'wb_pause_seconds': (http_498_timer(Marketplace.WB) or (0, False))[0]}

    @app.get('/api/v1/marketplaces', dependencies=auth)
    async def marketplaces():
        return {'items': [{'id': key.value, 'capabilities': public_data(service.registry.get(key).capabilities)}
                          for key in service.registry.available()], 'live_enabled': allow_live, 'interactive_enabled': False, 'headless_enabled': allow_headless,
                'saved_enabled': allow_saved,
                'max_cards': min(5, configuration.collection.limits.max_cards),
                'max_reviews': min(500, configuration.collection.limits.max_reviews), 'labels': FEATURE_NAMES}

    def preview_status(preview):
        if preview.task.done():
            exc = preview.task.exception()
            status = 429 if isinstance(exc, RateLimited) else 502
            raise HTTPException(status, collection_error(exc))
        return {'id': preview.id, 'message': preview.message, 'product_image': preview.product_image,
                'variants': None if preview.variants is None else [
            {'sku': str(variant.sku), 'title': variant.title, 'image': safe_image(variant.image)}
            for variant in preview.variants
        ]}

    @app.post('/api/v1/preview', status_code=202, dependencies=auth)
    async def open_preview(body: ProductInput):
        if not allow_headless or body.marketplace != Marketplace.WB.value:
            raise HTTPException(422, 'Выбор вариантов доступен для WB в серверном Chromium')
        try:
            market, sku, _ = parse_input(Marketplace.WB, body.value)
            if sku is None:
                raise ValueError
        except (ValueError, LiveError):
            raise HTTPException(422, 'Введите артикул или прямую ссылку Wildberries') from None
        if configuration.cache.default_mode in (CacheMode.OFFLINE, CacheMode.REANALYZE):
            raise HTTPException(422, 'Настройки Web разрешают анализ только без сети')
        if not runtime.ready:
            raise HTTPException(503, 'Серверные ресурсы не готовы')
        jobs.preview = ProductPreview(runtime, project, market, sku, body.value, jobs.preview)
        return preview_status(jobs.preview)

    @app.get('/api/v1/preview/{preview_id}', dependencies=auth)
    async def get_preview(preview_id: UUID):
        if jobs.preview is None or jobs.preview.id != preview_id:
            raise HTTPException(404, 'Загрузите варианты товара заново')
        return preview_status(jobs.preview)

    @app.delete('/api/v1/preview/{preview_id}', dependencies=auth)
    async def close_preview(preview_id: UUID):
        if jobs.preview is not None and jobs.preview.id == preview_id:
            preview, jobs.preview = jobs.preview, None
            await preview.close()
        return Response(status_code=204)

    @app.post('/api/v1/analyses', status_code=202, dependencies=auth)
    async def submit(body: Submission):
        try:
            market = Marketplace(body.marketplace)
            adapter = service.registry.get(market)
            by_url = '://' in body.value
            if by_url and service.registry.identify(body.value) != market:
                raise ValueError('marketplace mismatch')
        except ValueError:
            raise HTTPException(422, 'Неизвестный маркетплейс или неподдерживаемая ссылка') from None
        if body.interactive:
            raise HTTPException(422, 'Режим браузера задаётся при запуске Web')
        mode = body.collection_mode or (
            'headless' if body.live and allow_headless and adapter.capabilities.web_headless else 'http')
        if mode == 'headless' and (not body.live or not allow_headless
                                                    or not adapter.capabilities.web_headless):
            raise HTTPException(422, 'Фоновый браузерный сбор недоступен')
        if body.live and (not allow_live or (mode == 'http' and not adapter.capabilities.web_http)):
            raise HTTPException(422, 'Реальный сбор для этой площадки недоступен')
        if mode == 'saved' and (not body.live or not allow_saved or market != Marketplace.WB):
            raise HTTPException(422, 'Повторный анализ сохранённых выборок доступен только локально для WB')
        limits = configuration.collection.limits
        if body.card_limit > limits.max_cards or body.review_limit > limits.max_reviews:
            raise HTTPException(422, 'Лимиты превышают настройки сервера')
        preview = None
        if body.preview_id is not None:
            if mode != 'headless' or body.card_limit != 1:
                raise HTTPException(422, 'Предпросмотр используется для одной карточки в серверном Chromium')
            preview = jobs.preview
            if (preview is None or preview.id != body.preview_id
                    or preview.market != market or preview.value != body.value):
                raise HTTPException(409, 'Загрузите варианты для указанного товара')
            preview_status(preview)
            if preview.variants is None:
                raise HTTPException(409, 'Варианты ещё загружаются')
        variant_sku = int(body.variant_sku) if body.variant_sku is not None else None
        if variant_sku is not None and (
            preview is None or not any(v.sku == variant_sku for v in preview.variants)
        ):
            raise HTTPException(422, 'Выбранный вариант отсутствует в списке товара')
        return jobs.submit(AnalysisRequest(market, body.value, by_url, body.card_limit,
            body.review_limit, live=body.live, source_mode=mode if body.live else None,
            show_browser=False), preview, variant_sku)

    @app.get('/api/v1/analyses', dependencies=auth)
    async def history():
        return [jobs.describe(t.run.id) for t in reversed(jobs.queue.tasks)]

    @app.post('/api/v1/analyses/clear', dependencies=auth)
    async def clear():
        jobs.clear()
        return {'status': 'ok'}

    @app.get('/api/v1/analyses/{run_id}', dependencies=auth)
    async def status(run_id: UUID):
        return jobs.describe(run_id)

    @app.post('/api/v1/analyses/{run_id}/cancel', dependencies=auth)
    async def cancel(run_id: UUID):
        jobs.lookup(run_id)
        await jobs.cancel(run_id)
        return jobs.describe(run_id)

    @app.get('/api/v1/analyses/{run_id}/result', dependencies=auth)
    async def result(run_id: UUID):
        task = jobs.lookup(run_id)
        if task.result is None:
            raise HTTPException(409, 'Результат ещё недоступен')
        return public_data(task.result)

    @app.get('/api/v1/analyses/{run_id}/dashboard', dependencies=auth)
    async def dashboard_result(run_id: UUID):
        task = jobs.lookup(run_id)
        if task.result is None:
            raise HTTPException(409, 'Результат ещё недоступен')
        return dashboard(task.result)

    def metric_evidence(run_id, card_index, scope, metric):
        task = jobs.lookup(run_id)
        if task.result is None or not 0 <= card_index < len(task.result.cards):
            raise HTTPException(404, 'Карточка не найдена')
        card = task.result.cards[card_index]
        rows = reviews_for_metric(card, scope, metric)
        if not rows:
            raise HTTPException(404, 'Список отзывов недоступен для этой метрики')
        return card, rows

    @app.get('/api/v1/analyses/{run_id}/cards/{card_index}/metrics/{scope}/{metric}/reviews', dependencies=auth)
    async def metric_reviews(run_id: UUID, card_index: int, scope: int, metric: str):
        card, rows = metric_evidence(run_id, card_index, scope, metric)
        return {
            "reviews": [review_row(card, scope, metric, review,
                                   jobs.feedback.get((run_id, review.id)) == "saved") for review in rows],
            "sections": feedback_sections(),
        }

    @app.post('/api/v1/analyses/{run_id}/cards/{card_index}/metrics/{scope}/{metric}/reviews/{review_id}/feedback',
              dependencies=auth)
    async def correct_review(run_id: UUID, card_index: int, scope: int, metric: str, review_id: UUID, body: FeedbackBody):
        card, rows = metric_evidence(run_id, card_index, scope, metric)
        review = next((review for review in rows if review.id == review_id), None)
        if review is None or not can_correct(card, scope, metric, review):
            raise HTTPException(404, 'Исправление для этого отзыва недоступно')
        key = (run_id, review_id)
        state = jobs.feedback.get(key)
        if state == "saved":
            return {"status": "saved"}
        if state == "saving":
            raise HTTPException(409, 'Исправление уже сохраняется')
        try:
            correction = build_feedback(run_id, card, metric, review, body.labels)
        except ValueError:
            raise HTTPException(422, 'Недопустимая оценка отзыва') from None
        jobs.feedback[key] = "saving"
        try:
            await asyncio.to_thread(save_review_feedback_blocking, project, correction)
        except Exception as exc:
            raise HTTPException(503, 'Не удалось сохранить исправление. Проверьте подключение к базе данных.') from exc
        else:
            if run_id in jobs.messages:
                jobs.feedback[key] = "saved"
        finally:
            if jobs.feedback.get(key) == "saving":
                del jobs.feedback[key]
        return {"status": "saved"}

    @app.get('/api/v1/analyses/{run_id}/export', dependencies=auth)
    async def export(run_id: UUID, format: str = 'json'):
        task = jobs.lookup(run_id)
        if task.result is None:
            raise HTTPException(409, 'Результат ещё недоступен')
        report = build_report(task)
        if format not in ('json', 'html', 'xlsx'):
            raise HTTPException(422, 'Supported formats: json, html, xlsx')
        headers = {'Content-Disposition': f'attachment; filename="reviewlens-{run_id}.{format}"'}
        if format == 'json':
            return JSONResponse(public_data(report), headers=headers)
        if format == 'xlsx':
            buffer = BytesIO()
            write_report_xlsx(report, buffer)
            return Response(buffer.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                            headers=headers)
        return HTMLResponse(render_html(report), headers=headers)

    return app
