# Карта репозитория ReviewLens

<!-- reviewlens-codex-context:v1 -->

Генерируется из Git (имена существующих отслеживаемых и неигнорируемых файлов). Не является результатом тестирования.
Не читайте всё дерево. Начните с подходящего маршрута и его прямых зависимостей. Проверяйте фактические сигнатуры в коде.

## Маршруты по задачам

### core — $reviewlens-core

- `src/reviewlens/application/analysis_service.py`
- `src/reviewlens/application/dto`
- `src/reviewlens/application/jobs.py`
- `src/reviewlens/application/scheduler.py`
- `src/reviewlens/analysis/engine.py`
- `src/reviewlens/analysis/content_metrics.py`
- `src/reviewlens/reporting`
- Тесты: `tests/unit/test_architecture_v2.py`, `tests/unit/test_desktop_service.py`, `tests/unit/test_reporting.py`, `tests/unit/test_retry_queue.py`, `tests/unit/test_review_content_metrics.py`, `tests/unit/test_semantic_analysis.py`, `tests/unit/test_statistical_analysis.py`, `tests/unit/test_task_queue.py`.

### web — $reviewlens-web

- `src/reviewlens/presentation/web/app.py`
- `src/reviewlens/presentation/web/runtime.py`
- `src/reviewlens/presentation/web/static`
- `tests/web`
- `deploy/web`
- `start_web.ps1`
- Тесты: `tests/web/test_saved_and_restriction.py`, `tests/web/test_web.py`.

### desktop — $reviewlens-desktop

- `src/reviewlens/presentation/desktop/app.py`
- `src/reviewlens/presentation/desktop/main_window.py`
- `src/reviewlens/presentation/desktop/workers.py`
- `src/reviewlens/presentation/desktop/visuals.py`
- `src/reviewlens/presentation/desktop/variant_picker.py`
- `src/reviewlens/ui/app.py`
- Тесты: `tests/unit/test_absa_desktop.py`, `tests/unit/test_desktop_service.py`, `tests/unit/test_metric_evidence_and_card_assessment.py`, `tests/unit/test_metric_labels_exports_and_collection_limits.py`, `tests/unit/test_review_dialog_and_feedback.py`, `tests/unit/test_review_photos_and_cancellation.py`, `tests/unit/test_ui_controls_and_display_formatting.py`, `tests/unit/test_ui_layout.py`, `tests/unit/test_ui_visuals.py`.

### marketplace — $reviewlens-marketplace

- `src/reviewlens/collection/contracts.py`
- `src/reviewlens/collection/registry.py`
- `src/reviewlens/collection/marketplaces/wb`
- `src/reviewlens/marketplaces/live`
- `LIVE_COLLECTION.md`
- Тесты: `tests/unit/test_dom_pool.py`, `tests/unit/test_live_498.py`, `tests/unit/test_live_collection.py`, `tests/unit/test_live_diagnostics.py`, `tests/unit/test_live_recovery.py`, `tests/unit/test_live_transport_modes.py`, `tests/unit/test_metric_labels_exports_and_collection_limits.py`, `tests/unit/test_product_input_and_collection_completion.py`, `tests/unit/test_queue_capacity_and_transport_denials.py`, `tests/unit/test_wb_collection.py`, `tests/unit/test_wb_incremental_collection.py`, `tests/unit/test_wb_variants.py`, `tests/unit/test_wb_visible.py`.

### testing — $reviewlens-testing

- `tests/unit`
- `tests/integration`
- `tests/web`
- `.github/workflows`
- `scripts/verify_clean_install.ps1`
- `pyproject.toml`

### ml — $reviewlens-ml

- `src/reviewlens/analysis/absa.py`
- `src/reviewlens/analysis/semantic`
- `ml`
- `docs/ML_ARCHITECTURE.md`
- `docs/MODEL_CARD.md`
- Тесты: `tests/unit/test_absa_desktop.py`, `tests/unit/test_absa_jsonl.py`, `tests/unit/test_absa_splitter.py`, `tests/unit/test_review_content_metrics.py`, `tests/unit/test_semantic_analysis.py`.

### database — $reviewlens-database

- `src/reviewlens/storage`
- `src/reviewlens/cache`
- `migrations/versions`
- `scripts/migrate_local_db.py`
- `compose.yaml.example`
- Тесты: `tests/integration/test_postgres.py`, `tests/integration/test_review_feedback.py`, `tests/integration/test_wb_storage.py`.

### docs — $reviewlens-docs

- `AGENTS.md`
- `docs`
- `README.md`
- `Project.md`
- `CONTRIBUTING.md`
- `.agents/skills`

## Индекс пакетов

| Пакет/область | Файлов в индексе |
|---|---:|
| `.agents/skills` | 8 |
| `.github/workflows` | 3 |
| `config/absa.json.example` | 1 |
| `config/analysis.yaml.example` | 1 |
| `config/app.yaml.example` | 1 |
| `config/cache.yaml.example` | 1 |
| `config/collection.yaml.example` | 1 |
| `config/database.yaml.example` | 1 |
| `config/dom_pool.yaml.example` | 1 |
| `config/grouping.yaml.example` | 1 |
| `config/live.yaml.example` | 1 |
| `config/logging.yaml.example` | 1 |
| `config/marketplaces` | 1 |
| `config/models.yaml.example` | 1 |
| `config/orchestration.yaml.example` | 1 |
| `config/scoring.yaml.example` | 1 |
| `deploy/web` | 4 |
| `docs/ANNOTATION_GUIDE.md` | 1 |
| `docs/ARCHITECTURE.md` | 1 |
| `docs/ARCHITECTURE_V2.md` | 1 |
| `docs/CODEX_WORKFLOW.md` | 1 |
| `docs/DATASET.md` | 1 |
| `docs/DECISIONS.md` | 1 |
| `docs/EVALUATION.md` | 1 |
| `docs/ML_ARCHITECTURE.md` | 1 |
| `docs/MODEL_CARD.md` | 1 |
| `docs/PRODUCT_ROADMAP.md` | 1 |
| `docs/REPOSITORY_MAP.md` | 1 |
| `docs/ROADMAP.md` | 1 |
| `docs/STATUS.md` | 1 |
| `docs/TESTING.md` | 1 |
| `docs/WEB.md` | 1 |
| `migrations/env.py` | 1 |
| `migrations/versions` | 5 |
| `ml/README.md` | 1 |
| `ml/absa_archive.py` | 1 |
| `ml/assemble_v4.py` | 1 |
| `ml/datasets` | 7 |
| `ml/desktop_worker.py` | 1 |
| `ml/evaluation` | 2 |
| `ml/inference.py` | 1 |
| `ml/smoke.py` | 1 |
| `ml/tests` | 4 |
| `ml/training` | 3 |
| `scripts/clean_install_source.py` | 1 |
| `scripts/codex_context.py` | 1 |
| `scripts/migrate_local_db.py` | 1 |
| `scripts/pack_absa.ps1` | 1 |
| `scripts/prepare_local.py` | 1 |
| `scripts/setup.ps1` | 1 |
| `scripts/setup_ml.ps1` | 1 |
| `scripts/smoke_test.ps1` | 1 |
| `scripts/smoke_test_db.ps1` | 1 |
| `scripts/verify_clean_install.ps1` | 1 |
| `scripts/verify_component.ps1` | 1 |
| `scripts/verify_component.py` | 1 |
| `src/reviewlens/__init__.py` | 1 |
| `src/reviewlens/__main__.py` | 1 |
| `src/reviewlens/analysis` | 12 |
| `src/reviewlens/application` | 11 |
| `src/reviewlens/bootstrap.py` | 1 |
| `src/reviewlens/cache` | 4 |
| `src/reviewlens/cli` | 9 |
| `src/reviewlens/collection` | 27 |
| `src/reviewlens/collectors` | 2 |
| `src/reviewlens/config` | 4 |
| `src/reviewlens/domain` | 13 |
| `src/reviewlens/grouping` | 2 |
| `src/reviewlens/marketplaces` | 20 |
| `src/reviewlens/normalization` | 4 |
| `src/reviewlens/observability` | 2 |
| `src/reviewlens/orchestration` | 3 |
| `src/reviewlens/presentation` | 32 |
| `src/reviewlens/reporting` | 10 |
| `src/reviewlens/scoring` | 2 |
| `src/reviewlens/storage` | 14 |
| `src/reviewlens/ui` | 17 |
| `tests/conftest.py` | 1 |
| `tests/integration` | 4 |
| `tests/unit` | 38 |
| `tests/web` | 2 |
| `Корень` | 14 |

Всего: 334 файлов в ограниченном индексе. Фикстуры, история, окружения, веса, секреты и генерируемые данные не включены.

Обновление: `python scripts/codex_context.py map`. Проверка: `python scripts/codex_context.py check`.
