---
name: reviewlens-core
description: "Change shared analysis, DTO, scoring, jobs, metrics or reporting; use for Desktop/Web result inconsistencies."
---

# ReviewLens — core

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/application/analysis_service.py`
- Entry: `src/reviewlens/application/dto`
- Entry: `src/reviewlens/application/jobs.py`
- Entry: `src/reviewlens/application/scheduler.py`
- Entry: `src/reviewlens/analysis/engine.py`
- Entry: `src/reviewlens/analysis/content_metrics.py`
- Entry: `src/reviewlens/reporting`

## Workflow
Проверь общий AnalysisService, DTO, engine и reporting. Определи инварианты результата и регрессионную выборку. Меняй вычисления один раз в ядре; проверь всех потребителей и экспорт. Учитывай отсутствующие признаки и provenance. Не импортируй Qt/FastAPI или конкретный адаптер в общий анализ.

При неизвестном пути: `python scripts/codex_context.py route core`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
При изменении общего кода проверь core, desktop и web; сопоставь результаты и сериализацию.

Windows: `./scripts/verify_component.ps1 -Component core`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
