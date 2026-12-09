---
name: reviewlens-desktop
description: "Develop or debug PySide6 Desktop, Qt layout, workers, signals, variant picker or statistics widgets."
---

# ReviewLens — desktop

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/presentation/desktop/app.py`
- Entry: `src/reviewlens/presentation/desktop/main_window.py`
- Entry: `src/reviewlens/presentation/desktop/workers.py`
- Entry: `src/reviewlens/presentation/desktop/visuals.py`
- Entry: `src/reviewlens/presentation/desktop/variant_picker.py`
- Entry: `src/reviewlens/ui/app.py`

## Workflow
Начни с main_window, workers или конкретного widget. Разделяй Qt-сигналы, фоновые задачи и вычисления. Не блокируй UI-поток; не создавай лишние QApplication. Переиспользуй reporting и shared services. Сохраняй варианты, фото, списки отзывов и тему. Общий backend — требование, не повод дублировать сбор.

При неизвестном пути: `python scripts/codex_context.py route desktop`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Desktop unit, Qt smoke отдельно; при нативном сбое сохраните traceback и проверьте windows platform локально. При общих изменениях — web/core.

Windows: `./scripts/verify_component.ps1 -Component desktop`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
