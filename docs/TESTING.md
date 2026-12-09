# ReviewLens — тестирование

<!-- reviewlens-codex-context:v1 -->

## Быстрый маршрут
Из корня Windows: `.\scripts\verify_component.ps1 -Component web` (обратные слеши в путях). Компоненты: core, web, desktop, marketplace, testing, ml, database, docs, all. `-Preview` показывает команды; `-FixImports` разрешает сортировку; без него проверка read-only. Скрипт не устанавливает пакеты и не запускает Docker. Для database, ML и полной проверки предусмотрены явные opt-in флаги, см. ниже.

## Ruff и синтаксис
```powershell
.\.venv\Scripts\python.exe -m ruff check --select I --fix src/reviewlens/presentation/web tests/web
.\.venv\Scripts\python.exe -m ruff check src/reviewlens/presentation/web tests/web
.\.venv\Scripts\python.exe -m pytest tests/web -q
```
Пути примера относятся к Web. Не запускайте `--select I,RUF100 --fix`: частичный набор правил может снять действующие noqa. Не применять глобальные unsafe fixes. Проверять Ruff в настоящем корне, а не во временной копии.

## Выбор тестов
| Область | Проверки |
|---|---|
| Core | domain, analysis, DTO, очереди, reporting, архитектурные и регрессионные тесты |
| Web | tests/web; при shared core — core и Desktop |
| Desktop | UI, workers, метрики, отмена; offscreen, при сбое отдельно windows |
| Marketplace | контракты, фикстуры, DOM/HTTP и отказ/ограничения; live только отдельным явным действием |
| ML | тесты ABSA/семантики в основной среде; отдельные ml/tests при наличии и запросе |
| Database | сначала unit; integration только в проверенной тестовой БД |
| Docs | `python scripts/codex_context.py check` |

`-WithDatabase` разрешает integration, предварительно убедитесь, что тестовая БД поднята и не является рабочей. `-WithML` разрешает запуск тестов отдельной ML-среды при наличии `ml/tests`. `-Component all` запускает широкий unit/Web контур и Ruff; integration и ML всё равно отдельно. `-QtPlatform windows` — диагностика Qt локально. Не использовать реальные отзывы, обучение, сервер, основную БД и сетевые проверки для обычных unit-тестов. `pytest -m "not live"` исключает помеченные live-тесты; проверяйте неразмеченные тесты при добавлении новых.

## Чистая установка и CI
При изменении установщиков проверьте `scripts/verify_clean_install.ps1`, если существует, в изолированной копии по README/CONTRIBUTING. При изменении зависимостей — locked sync и проверка lock; при изменении миграций — обе схемы в тестовой среде. Не применять миграции рабочей БД без backup и явного разрешения. CI: `.github/workflows/`.

## Отчёт
Записать точные команды, Python/OS, число passed/failed/skipped, не запущенные сценарии и ограничения. Ruff pass не означает рабочий Chromium или модель; успешный синтетический тест не доказывает live-доступ.
