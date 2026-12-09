---
name: reviewlens-ml
description: "Work on ABSA, embeddings, model runtime, inference, evaluation, training or dataset methodology."
---

# ReviewLens — ml

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/analysis/absa.py`
- Entry: `src/reviewlens/analysis/semantic`
- Entry: `ml`
- Entry: `docs/ML_ARCHITECTURE.md`
- Entry: `docs/MODEL_CARD.md`

## Workflow
Начни с runtime/contract и соответствующего ML-документа. Сохраняй `.venv-ml`, версии весов и токенизатора, uncertainty, знаменатели, лицензии и provenance. Не загружай веса или датасеты в контекст, не запускай обучение без явного задания. Сравнение модели требует независимой разметки и фиксированного split. Не меняй историю экспериментов.

При неизвестном пути: `python scripts/codex_context.py route ml`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Основные ABSA/semantic unit; отдельный ML контур только по разрешению. Реальный инференс и бенчмарк отмечай отдельно.

Windows: `./scripts/verify_component.ps1 -Component ml`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
