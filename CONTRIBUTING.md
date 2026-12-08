# Гайд разработчика ReviewLens

ReviewLens — приложение на Python и PySide6 для сбора и анализа отзывов Wildberries. Основное окружение содержит интерфейс, сбор и статистику. Модель тематического анализа ABSA работает в отдельном CPU-процессе.

## Установка на Windows

Используйте PowerShell 5.1 или новее. Установите Git, `uv` и Docker Desktop с поддержкой Linux-контейнеров. Запустите Docker Desktop и откройте PowerShell. Установщик сам подберёт Python 3.12 и установит зависимости по `uv.lock`.

```powershell
git clone https://github.com/b-haley/ReviewLens.git
cd ReviewLens
.\setup.ps1
.\.venv\Scripts\python.exe -m reviewlens.ui.app
```

`setup.ps1` создаёт `.env` с локальными паролями, рабочие файлы настроек из шаблонов и окружения `.venv` и `.venv-ml`. Миграции сначала проверяются на тестовой PostgreSQL, затем применяются к новой основной базе. Для работы только с интерфейсом и статистикой на машине без Docker можно выполнить `.\setup.ps1 -SkipDatabase -SkipML`.

Чтобы проверить приложение на синтетической выборке, выполните команду ниже с настройками из чистой установки. Фикстура встроена в репозиторий.

```powershell
.\.venv\Scripts\python.exe -m reviewlens.cli.wb --query 'Demo headphones' --cards 1 --reviews 10
```

Для разработки тематических метрик попросите у сопровождающего архив `wb-absa-v4.zip`. Установка проверит хеши комплекта и пробный вывод модели на CPU. Версия модели задаётся в `config/absa.json`. Условия использования описаны в паспорте модели. [Паспорт ABSA](docs/MODEL_CARD.md)

```powershell
.\scripts\setup_ml.ps1 -ModelArchive 'C:\Downloads\wb-absa-v4.zip'
```

## Где менять код

| Если задача касается | Начните с |
|---|---|
| Интерфейса, метрик или экспорта | `src/reviewlens/ui/`, `src/reviewlens/reporting/` |
| Сбора отзывов, вариантов товара или состояния браузера | `src/reviewlens/marketplaces/live/`, [сбор WB](LIVE_COLLECTION.md) |
| Скоринга и анализа текста | `src/reviewlens/analysis/`, `src/reviewlens/scoring/`, [ML README](ml/README.md) |
| Базы данных и сохранения обратной связи | `src/reviewlens/storage/`, `migrations/` |

Держите предметную логику независимой от Qt и сети, а долгие операции запускайте вне UI-потока. Для проверки разбора страниц и ответов используйте фикстуры. Живой сбор проверяйте отдельно с действующими ограничениями Wildberries. [Архитектура](docs/ARCHITECTURE.md)

## Проверки перед pull request

Из корня проекта выполните:

```powershell
.\.venv\Scripts\python.exe -m ruff check src tests migrations scripts ml
.\.venv\Scripts\python.exe -m pytest tests/unit -q
.\.venv\Scripts\python.exe -m reviewlens doctor
.\.venv\Scripts\python.exe -m reviewlens.ui.app --smoke
```

Для изменений ML запустите `.\.venv-ml\Scripts\python.exe -m pytest ml/tests -q`. Если менялись схема или доступ к БД, подготовьте отдельную тестовую базу и выполните интеграционные тесты:

```powershell
docker compose --profile test up -d --wait postgres-test
.\.venv\Scripts\python.exe scripts/migrate_local_db.py --target test
.\.venv\Scripts\python.exe -m reviewlens db smoke --test
$env:REVIEWLENS_RUN_DB_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest tests/integration -q
Remove-Item Env:\REVIEWLENS_RUN_DB_TESTS
```

Изменения схемы добавляйте отдельной ревизией Alembic. Для обновления существующей основной базы сохраните резервную копию и используйте `.\setup.ps1 -MigrateExisting`. Чтобы остановить оба контейнера и сохранить данные, выполните `docker compose --profile test stop postgres postgres-test`.

## Воспроизводимая установка

На Windows с запущенным Docker Desktop выполните:

```powershell
.\scripts\verify_clean_install.ps1
```

Проверка копирует отслеживаемые Git исходники из рабочего дерева и предусмотренные новые файлы установщика. Она не копирует `.env`, рабочие конфиги, базы или модели; использует уникальный Compose-проект и отдельные свободные порты. Первый запуск выполняет `setup.ps1 -Verify`, второй проверяет сохранение `.env` по SHA-256. Удаляются только временные ресурсы; при ошибке директория сохраняется, `-KeepCopy` сохраняет её также при успехе. Для проверки реальной модели передайте `-ModelArchive`; для частичной проверки доступны `-SkipDatabase`, `-SkipML`, `-SkipBrowser`. Частичный прогон не заменяет полный.

В случае сбоя сохраните последние строки `[RUN]`, сообщение об ошибке и вывод faulthandler. Код `-1073741819` (`0xC0000005`) означает нативное нарушение доступа к памяти. Для диагностики Qt повторите `.\scripts\verify_clean_install.ps1 -QtPlatform windows` (по умолчанию `offscreen`). Не объявляйте hotfix проверенным до успешного полного прогона.

CI: workflow Unit checks содержит Windows jobs `core` (locked зависимости, Chromium, GUI, Ruff, unit, повторная установка) и `ml-cpu` (отдельная среда и ML-тесты без приватных весов). Workflow PostgreSQL integration checks на Ubuntu проверяет обе БД, повтор миграций, smoke и интеграционные тесты. Оба запускаются по push, pull request и вручную через Actions. Фактический результат проверяйте для конкретного SHA; см. [STATUS](docs/STATUS.md).

## Ветка и pull request

```powershell
git switch main
git pull --ff-only
git switch -c feature/review-export
```

Вносите связанные изменения в одной ветке. Перед отправкой просмотрите `git diff` и `git status`. Храните `.env`, рабочие конфигурации, веса, отчёты и данные отзывов локально. Общие настройки меняйте в шаблонах `*.example`.

Отправьте ветку и откройте pull request в `main`. Если у вас нет доступа на запись, отправьте ветку в свой форк. В описании укажите, что поменялось для пользователя, как проверить результат и нужны ли миграции или настройки. Для изменений интерфейса приложите скриншот с синтетическими данными. Дождитесь [Windows-проверок](.github/workflows/unit-tests.yml) и [интеграции PostgreSQL](.github/workflows/integration-tests.yml) в GitHub Actions.
