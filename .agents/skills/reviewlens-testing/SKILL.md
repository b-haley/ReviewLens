---
name: reviewlens-testing
description: "Investigate pytest or Ruff failures, CI, regression tests, reproducible installation and verification."
---

# ReviewLens — testing

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `tests/unit`
- Entry: `tests/integration`
- Entry: `tests/web`
- Entry: `.github/workflows`
- Entry: `scripts/verify_clean_install.ps1`
- Entry: `pyproject.toml`

## Workflow
Воспроизведи точную падающую команду в текущем окружении; определи первую причину, а не исправляй все подряд. Используй целевой Ruff и соответствующий pytest; I отдельно от RUF100. Не подавляй ошибки без обоснования. Не меняй lock или тесты без причины. CI и чистая установка требуют отдельной проверки.

При неизвестном пути: `python scripts/codex_context.py route testing`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Выбери минимальную область, затем расширь до всех зависимых компонентов; укажи passed/failed/skipped и не запущенные проверки.

Windows: `./scripts/verify_component.ps1 -Component testing`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
