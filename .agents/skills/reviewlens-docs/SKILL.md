---
name: reviewlens-docs
description: "Maintain ReviewLens Markdown documentation, AGENTS.md, repository map, status, roadmap and project Skills."
---

# ReviewLens — docs

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `AGENTS.md`
- Entry: `docs`
- Entry: `README.md`
- Entry: `Project.md`
- Entry: `CONTRIBUTING.md`

## Workflow
Определи документ-владелец информации. Сверь изменения с git diff и точечными исходниками. Не повторяй стек/архитектуру во всех MD. Не меняй историю ADR и ML-результатов. Разделяй реализацию, подтверждение, планы и ограничения. Обнови карту после перемещения файлов и соответствующий Skill при изменении точек входа.

При неизвестном пути: `python scripts/codex_context.py route docs`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Проверь `scripts/codex_context.py check`; при изменении файлов сначала обнови карту. Продуктовые тесты не нужны для чистой документации.

Windows: `./scripts/verify_component.ps1 -Component docs`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
