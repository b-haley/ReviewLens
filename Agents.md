\# AGENTS.md



\## Проект

Десктоп-приложение PySide6 + qasync: сбор и анализ отзывов WB/Ozon.

Стек: Python 3.12, SQLAlchemy 2 + Alembic, PostgreSQL + pgvector (Docker),

httpx, Playwright, sentence-transformers, pytest.



\## Команды

\- Зависимости: pip install -r requirements.txt

\- Тесты: pytest -q

\- Миграции: alembic upgrade head

\- Окружение БД поднимается скриптом start (Windows).



\## Правила

\- Минимальные диффы. Никакого попутного рефакторинга.

\- Type hints, явная обработка ошибок, logging вместо print.

\- Не блокировать GUI-поток; не смешивать asyncio.run с циклом qasync.

\- Схема БД меняется только через Alembic-миграции и только по явной задаче.

\- Тесты не ходят в сеть и в живую БД: фикстуры/моки.

\- Секреты только в .env; .env не коммитить.



\## Запреты

\- Не заменять PostgreSQL на SQLite.

\- Не добавлять инсталлятор/сборку exe.

\- Не менять публичные интерфейсы адаптеров без явного указания.

\- Не трогать scoring-веса без задачи на это.

