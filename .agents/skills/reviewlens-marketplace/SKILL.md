---
name: reviewlens-marketplace
description: "Add or fix marketplace adapters, Wildberries collection, HTTP/DOM parsing, normalization, provenance or cache coverage."
---

# ReviewLens — marketplace

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/collection/contracts.py`
- Entry: `src/reviewlens/collection/registry.py`
- Entry: `src/reviewlens/collection/marketplaces/wb`
- Entry: `src/reviewlens/marketplaces/live`
- Entry: `LIVE_COLLECTION.md`

## Workflow
Изучи контракт, реестр, capability, адаптер и одну подходящую фикстуру. Не меняй ядро ради отдельной площадки. Сохраняй marketplace-scoped ID, границы подтверждённого SKU и DOM-наблюдений. Отказы, CAPTCHA и rate limits обрабатывай явно; не обходи ограничения, не делай автоматический live-сбор. Не сохраняй неподтверждённое как достоверные данные.

При неизвестном пути: `python scripts/codex_context.py route marketplace`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Контрактные и фикстурные тесты, регрессии HTTP/DOM и отказов, без live по умолчанию.

Windows: `./scripts/verify_component.ps1 -Component marketplace`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
