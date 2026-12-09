---
name: reviewlens-web
description: "Develop or debug ReviewLens Web, FastAPI, REST API, browser runtime, frontend or Desktop UI parity."
---

# ReviewLens — web

## Scope
Use only when the task matches this skill; follow root AGENTS.md. Do not load unrelated skills.

## Точки входа (от корня)
- Entry: `src/reviewlens/presentation/web/app.py`
- Entry: `src/reviewlens/presentation/web/runtime.py`
- Entry: `src/reviewlens/presentation/web/static`
- Entry: `tests/web`
- Entry: `deploy/web`
- Entry: `start_web.ps1`

## Workflow
Определи frontend/API/runtime/application. При паритете прочитай соответствующий Desktop widget и общие функции reporting. Используй общий исполнитель и серверные ресурсы; не запускай сбор в JS. Проверь readiness, отмену, очередь, авторизацию, лимиты, закрытие ресурсов. HTTP 498/429 или CAPTCHA — корректный отказ, не обход. Сохранённые данные явно исторические.

При неизвестном пути: `python scripts/codex_context.py route web`. Прочитай только нужную документацию из AGENTS.md, затем исходники и прямых потребителей.

## Проверки
Web API и синтаксис JS; при shared core — core и desktop. Визуальный паритет подтверждать реальным браузером.

Windows: `./scripts/verify_component.ps1 -Component web`. Используй `-Preview` для списка команд; `-FixImports` только для изменённых областей или явно согласованной сортировки. При необходимости используй более узкие точечные команды из TESTING.md.

## Завершение
Отчитайся об изменениях, фактических проверках и ограничениях; обнови только затронутые документы.
