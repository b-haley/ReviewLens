---
name: reviewlens-database
description: "Change PostgreSQL, Alembic migrations, repositories, cache, storage or transactional integrity."
---

# ReviewLens — database

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/storage`
- Entry: `src/reviewlens/cache`
- Entry: `migrations/versions`
- Entry: `scripts/migrate_local_db.py`
- Entry: `compose.yaml.example`

## Workflow
Изучи схемы, ревизии и Unit of Work. Не читать секреты, не менять рабочую БД и не удалять тома. Сначала unit и SQL/миграции в изолированной тестовой БД. Миграция существующей основной базы только после backup и явного разрешения. Учитывай marketplace-scoped ID и provenance.

При неизвестном пути: `python scripts/codex_context.py route database`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Unit storage/cache, затем integration только с явно подтверждённой тестовой БД. Не запускать миграции автоматически.

Windows: `./scripts/verify_component.ps1 -Component database`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
