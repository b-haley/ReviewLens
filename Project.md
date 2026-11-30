Архитектура проекта: ReviewLens
Тип проекта: desktop-приложение для сбора и объяснимого анализа отзывов маркетплейсов.

Версия архитектуры: 1.0
Маркетплейсы: Wildberries (WB), Ozon
Целевая платформа: Windows
Язык разработки: Python
Архитектурный подход: Modular Monolith, Clean Architecture, Ports and Adapters.
Принятое допущение: в исходном задании определено содержание разделов 1–7 и 21, но отсутствует содержание разделов 8–20. Их назначение определено в настоящем документе так, чтобы архитектура была самодостаточной: модель данных, PostgreSQL, конфигурация, сбор данных, обработка вариантов, оркестрация, скоринг, интерфейс, обработка ошибок, тестирование, логирование, безопасность и критерии готовности.

1. Общая идея и цели проекта
1.1. Назначение
ReviewLens — локальное Python-приложение для сбора, хранения и анализа отзывов о товарах на маркетплейсах Wildberries и Ozon.

Приложение выявляет статистические, текстовые, временные и семантические паттерны, которые могут свидетельствовать о неестественной активности среди отзывов.

Результат анализа — объяснимый числовой скоринг с указанием конкретных признаков, исходных данных и ограничений анализа.

Приложение не устанавливает факт накрутки, не определяет достоверность отдельного отзыва и не обвиняет продавцов или авторов отзывов.
1.2. Функциональные возможности
- Выбор одного или двух маркетплейсов.
- Поиск товаров по поисковому запросу.
- Получение товаров по ссылке на товар или категорию.
- Ограничение количества собираемых карточек и отзывов.
- Настройка минимального количества отзывов для анализа.
- Настройка режима сортировки.
- Параллельный запуск пайплайнов WB и Ozon.
- Определение принадлежности вариантов товара к одной карточке.
- Разделение разных моделей товара внутри общей карточки.
- Сбор, нормализация и дедупликация отзывов.
- Хранение данных в PostgreSQL.
- Повторное использование ранее собранных данных.
- Инкрементальное обновление отзывов.
- Статистический, текстовый и семантический анализ.
- Расчёт объяснимого скоринга.
- Отображение подозрительных отзывов, кластеров и временных аномалий.
- Просмотр истории проверок.
- Экспорт результатов анализа.
1.3. Архитектурные принципы
Принцип	Применение
Modular Monolith	Одно приложение с изолированными функциональными модулями
Clean Architecture	Бизнес-логика не зависит от UI, PostgreSQL и HTTP-клиентов
Ports and Adapters	Маркетплейсы и хранилище подключаются через интерфейсы
Separation of Concerns	Сбор, нормализация, хранение и анализ разделены
Configuration-driven	Изменяемые параметры вынесены в конфигурацию
Explainability	Каждый результат скоринга сопровождается объяснением
Idempotency	Повторные операции не создают дубликаты
Incremental Development	Каждый этап имеет самостоятельный критерий проверки
Reproducibility	Результат привязан к данным, конфигурации и версии алгоритма
Offline-first analysis	Собранные данные можно повторно анализировать без обращения к маркетплейсам

1.4. Общая схема приложения
1.5. Границы системы
Приложение работает локально. PostgreSQL запускается в Docker Desktop, Python-приложение — в Windows через виртуальное окружение.

Desktop UI является клиентским представлением прикладного слоя. Бизнес-логика не размещается в обработчиках элементов интерфейса, поэтому архитектура не зависит от способа взаимодействия с пользователем.

HTTP-сервер, REST API, мобильное приложение, пользовательские аккаунты и многопользовательский режим не входят в текущий scope.
2. Технологический стек
2.1. Основной стек
Технология	Назначение	Обоснование
Python 3.15.2	Основной язык	Поддержка асинхронности, типизации и библиотек анализа данных
VS Code	Среда разработки	Отладка, тестирование, интеграция с Git
Git + GitHub	Контроль версий	Поэтапная разработка, история изменений
Docker Desktop	Инфраструктура	Изолированный запуск PostgreSQL
Docker Compose	Управление контейнерами	Воспроизводимое окружение
PostgreSQL 16	Основная БД	Транзакции, индексы, ограничения целостности, JSONB
pgvector	Хранение эмбеддингов	Векторный поиск средствами PostgreSQL
SQLAlchemy 2.x	Работа с БД	ORM, транзакции, асинхронные сессии
psycopg 3	Драйвер PostgreSQL	Поддержка синхронных и асинхронных подключений
Alembic	Миграции	Версионирование схемы БД
Pydantic 2.x	DTO и валидация	Типизированные контракты между модулями
pydantic-settings	Конфигурация	Загрузка и валидация настроек
PyYAML	Конфигурационные файлы	Читаемый формат вложенных настроек
HTTPX	HTTP-клиент	Асинхронные запросы, connection pooling
Playwright	Работа с браузером	Получение разрешённых публичных данных при необходимости JavaScript
Beautiful Soup 4	HTML-парсинг	Извлечение данных из HTML
asyncio	Оркестрация	Параллельное выполнение сетевых операций
Typer	CLI	Независимый запуск и проверка модулей
NumPy	Численные вычисления	Работа с массивами и векторами
pandas	Статистический анализ	Группировка, агрегация, временные ряды
SciPy	Статистика	Робастные статистические показатели
datasketch	Near-duplicates	MinHash и LSH
sentence-transformers	Семантический анализ	Получение эмбеддингов текстов
PyTorch CPU	ML runtime	Локальный inference без обязательного GPU
scikit-learn	Кластеризация	Группировка похожих текстов
PySide6	Desktop UI	Официальные Python bindings для Qt 6
Matplotlib	Визуализация	Временные графики и распределения
Jinja2	Отчёты	Генерация локальных HTML-отчётов
pytest	Тестирование	Unit, integration и regression tests
pytest-asyncio	Асинхронные тесты	Проверка асинхронных модулей
respx	HTTP mocking	Тестирование адаптеров без сети
Ruff	Линтинг и форматирование	Единый стиль кода
mypy	Статическая типизация	Проверка контрактов между модулями
uv	Управление зависимостями	Виртуальное окружение и lock-файл

Выбранная комбинация PySide6 и pgvector позволяет реализовать полноценный desktop-интерфейс и локальную работу с векторными данными без отдельного сервера приложения. 

doc.qt.io+1

2.2. Модель семантического анализа
Принятое допущение: начальная модель — sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2.

Характеристики:
Параметр	Значение
Поддержка русского языка	Да
Размерность эмбеддинга	384
Устройство	CPU
Режим	Inference
Дообучение	Нет
Нормализация векторов	L2
Метрика сходства	Cosine similarity

Модель поддерживает многоязычные тексты и формирует 384-мерные эмбеддинги. 

Hugging Face

Название модели, конкретная ревизия, размерность, размер батча, параметры токенизации и пороги сходства задаются конфигурацией.
2.3. Распределение компонентов
Компонент	Место запуска
Python-приложение	Windows
Desktop UI	Windows
CLI	Windows
HTTP-клиенты	Windows
Playwright	Windows
ML-модель	Windows
PostgreSQL + pgvector	Docker
Тестовая PostgreSQL	Отдельный Docker-контейнер
Логи	var/logs/
Файлы ML-моделей	var/models/
Экспортированные отчёты	var/reports/

Python-приложение не требует собственного Docker-контейнера.
2.4. Управление версиями зависимостей
- Версия Python фиксируется в .python-version.
- Прямые зависимости описываются в pyproject.toml.
- Полный набор разрешённых зависимостей фиксируется в uv.lock.
- Docker image PostgreSQL с pgvector фиксируется конкретным тегом или digest.
- Использование плавающего тега latest запрещено.
- Тяжёлые зависимости семантического анализа и UI выделяются в отдельные dependency groups.
- Обновление зависимостей сопровождается прохождением regression tests.
3. Модули проекта
3.1. Направление зависимостей
Presentation (UI / CLI)
            │
            ▼
       Application
            │
            ▼
          Domain

Infrastructure ──────► Application ports
Infrastructure ──────► Domain


Domain не импортирует Infrastructure, Presentation, SQLAlchemy, HTTPX или PySide6.

Прикладной слой работает через интерфейсы. Конкретные реализации связываются в composition root — модуле bootstrap.
3.2. Терминология
Сущность	Определение
Card	Объединённая карточка маркетплейса, содержащая варианты и общий пул отзывов
Variant	Конкретный вариант товара: SKU, размер, цвет, модель или комплектация
ProductGroup	Группа Variant, представляющих одну модель товара внутри Card
Review	Отзыв, принадлежащий Card и потенциально конкретному Variant
Job	Пользовательская задача с зафиксированными параметрами
Run	Одна попытка выполнения Job
Snapshot	Неизменяемый набор данных для конкретного анализа
AnalysisResult	Результат анализа ProductGroup или Card
Feature	Измеримый признак подозрительного паттерна
Evidence	Данные, объясняющие значение Feature
Cluster	Группа похожих Review
Embedding	Числовое представление текста Review

Card и ProductGroup — разные сущности. Card отражает структуру маркетплейса. ProductGroup отражает аналитически однородный товар.
3.3. Модуль domain
Назначение: бизнес-сущности и правила предметной области.

Ответственность: идентификация Card, Variant, Review, ProductGroup; состояния Job и Run; валидация лимитов; инварианты связей; доменные ошибки.

Публичные интерфейсы:
Интерфейс	Результат
CardIdentity	Идентичность Card в пределах маркетплейса
JobSpec.validate()	Проверенные параметры Job
Run.transition(status)	Допустимый переход состояния
ProductGroup.validate_membership()	Проверка принадлежности Variant
ReviewIdentity	Стабильный идентификатор Review

3.4. Модуль config
Назначение: единый источник настроек приложения.

Ответственность: загрузка YAML, .env, параметров CLI; валидация; формирование неизменяемого снимка настроек; вычисление хэшей конфигурации.
Интерфейс	Результат
load_settings() -> Settings	Валидированная конфигурация
resolve_job_settings(request) -> JobSpec	Итоговые параметры Job
build_analysis_config_hash(settings) -> str	Хэш настроек анализа
validate_settings(settings) -> ValidationReport	Результат проверки конфигурации

3.5. Модуль marketplaces
Назначение: абстракция внешних маркетплейсов.

Каждый адаптер преобразует специфические структуры источника в унифицированные DTO. Прикладной слой не должен знать форматы JSON WB или Ozon.

Общий интерфейс MarketplaceAdapter:
Метод	Назначение
supports(input_type) -> bool	Проверка поддержки типа входных данных
search_cards(query, options, cursor) -> CardPage	Поиск Card
resolve_product(url) -> CardDTO	Разрешение ссылки на товар
list_category_cards(url, options, cursor) -> CardPage	Получение Card категории
get_card(external_id) -> CardDTO	Получение метаданных Card
get_variants(card_ref, cursor) -> VariantPage	Получение Variant
get_reviews(review_scope, options, cursor) -> ReviewPage	Получение страницы отзывов
get_capabilities() -> Capabilities	Доступные операции и режимы сортировки
healthcheck() -> SourceStatus	Диагностика источника

Реализации:
- WildberriesAdapter.
- OzonAdapter.
- SyntheticMarketplaceAdapter — детерминированный источник для тестирования.
Все сетевые методы являются асинхронными.
3.6. Модуль collectors
Назначение: управление процессом сбора данных.

Не содержит специфических URL и JSON-схем маркетплейсов.
Интерфейс	Назначение
DiscoveryService.discover(job_spec) -> DiscoveryResult	Поиск и дедупликация Card
CardCollector.collect(card_ref) -> CardBundle	Получение Card и Variant
ReviewCollector.collect(card, plan) -> CollectionResult	Первичный сбор Review
ReviewCollector.incremental_update(card, checkpoint) -> CollectionResult	Досбор новых Review
CollectionPlanner.build(request, cache_state) -> CollectionPlan	План сетевых операций

3.7. Модуль normalization
Назначение: преобразование данных разных источников в единый формат.
Интерфейс	Назначение
normalize_card(dto) -> Card	Нормализация Card
normalize_variant(dto) -> Variant	Нормализация Variant
normalize_review(dto) -> Review	Нормализация Review
normalize_text(text) -> NormalizedText	Подготовка текста
normalize_timestamp(value) -> datetime	Преобразование даты в UTC
calculate_text_hash(text) -> str	SHA-256 нормализованного текста

3.8. Модуль grouping
Назначение: определение однородных групп товаров внутри Card.
Интерфейс	Назначение
VariantClassifier.classify(variant) -> VariantSignature	Выделение характеристик модели
ProductGroupResolver.resolve(card, variants) -> GroupingResult	Разделение Variant на ProductGroup
ReviewAssignmentService.assign(review, groups) -> AssignmentResult	Определение принадлежности Review
GroupingValidator.validate(result) -> GroupingDiagnostics	Проверка качества группировки

Группировка товаров не использует скоринг подозрительности отзывов.
3.9. Модуль storage
Назначение: персистентность PostgreSQL.

Содержит ORM-модели, реализацию репозиториев, управление сессиями и транзакциями.
Интерфейс	Назначение
CardRepository.get(identity) -> Card \| None	Получение Card
CardRepository.upsert(card) -> Card	Создание или обновление Card
VariantRepository.upsert_many(variants)	Сохранение Variant
ReviewRepository.upsert_many(reviews) -> WriteResult	Идемпотентная запись Review
ReviewRepository.select_for_snapshot(spec)	Выборка Review для анализа
ProductGroupRepository.save_revision(result)	Сохранение версии группировки
JobRepository.create(spec) -> Job	Создание Job
RunRepository.update_state(run_id, status)	Сохранение состояния Run
SnapshotRepository.create(spec) -> Snapshot	Фиксация входных данных анализа
AnalysisRepository.find_cached(key)	Получение готового анализа
AnalysisRepository.save(result)	Сохранение результатов
EmbeddingRepository.get_many(keys)	Получение кэшированных эмбеддингов
EmbeddingRepository.upsert_many(embeddings)	Запись эмбеддингов
UnitOfWork	Границы транзакции

3.10. Модуль cache
Назначение: определение необходимости обращения к сети и пересчёта анализа.
Интерфейс	Назначение
CachePolicy.evaluate(request, state) -> CacheDecision	Проверка пригодности кэша
CacheKeyBuilder.build_analysis_key(snapshot, settings)	Ключ результата анализа
CheckpointService.get(card, scope)	Получение позиции сбора
CheckpointService.save(checkpoint)	Сохранение позиции сбора
CacheService.invalidate(scope)	Логическая инвалидация

Кэш является частью PostgreSQL, а не отдельным файловым хранилищем.
3.11. Модуль analysis
Назначение: извлечение признаков из зафиксированной выборки Review.
Компонент	Публичный интерфейс
StatisticsAnalyzer	analyze(snapshot) -> FeatureSet
TemporalAnalyzer	analyze(snapshot) -> FeatureSet
MediaAnalyzer	analyze(snapshot) -> FeatureSet
AuthorAnalyzer	analyze(snapshot) -> FeatureSet
NearDuplicateAnalyzer	analyze(snapshot) -> ClusterResult
EmbeddingService	encode(texts, model_spec) -> EmbeddingSet
SemanticAnalyzer	analyze(snapshot, embeddings) -> ClusterResult
FeatureExtractor	extract(snapshot, analysis_profile) -> FeatureSet
AnalysisEngine	run(snapshot, profile) -> AnalysisResult

Модуль не обращается к маркетплейсам.
3.12. Модуль scoring
Назначение: преобразование признаков в объяснимый скоринг.
Интерфейс	Назначение
FeatureNormalizer.normalize(feature, config)	Приведение Feature к диапазону 0–1
ReviewScorer.score(features) -> ScoreResult	Скоринг Review
ProductGroupScorer.score(features) -> ScoreResult	Скоринг ProductGroup
CardScorer.aggregate(group_results) -> ScoreResult	Представление скоринга Card
ExplanationBuilder.build(result) -> ExplanationSet	Формирование объяснений
ConfidenceEvaluator.evaluate(coverage) -> ConfidenceResult	Оценка достаточности данных

3.13. Модуль orchestration
Назначение: управление жизненным циклом Job и Run.
Интерфейс	Назначение
JobService.create(request) -> Job	Создание Job
JobService.start(job_id) -> Run	Запуск Run
JobService.cancel(run_id)	Запрос отмены
JobService.retry(job_id) -> Run	Повторная попытка
PipelineRunner.run(run_context) -> RunResult	Запуск пайплайна
ProgressPublisher.publish(event)	Публикация прогресса
ResultQueryService.get(run_id) -> RunView	Получение результатов

3.14. Модуль reporting
Назначение: экспорт уже сохранённых результатов.
Интерфейс	Назначение
ReportBuilder.build(run_id) -> ReportData	Формирование данных отчёта
HtmlExporter.export(report, path) -> ExportResult	HTML-отчёт
CsvExporter.export(report, path) -> ExportResult	Табличный экспорт
JsonExporter.export(report, path) -> ExportResult	Машиночитаемый экспорт

Экспорт не запускает повторный сбор или анализ.
3.15. Модули ui и cli
ui предоставляет пользовательский интерфейс на PySide6. cli обеспечивает независимую проверку функциональности на каждом этапе.

Оба модуля используют общие application services и не обращаются к ORM-моделям напрямую.
3.16. Модуль bootstrap
Назначение: composition root.

Ответственность:
- Загрузка конфигурации.
- Инициализация логирования.
- Создание DB engine и HTTP-клиентов.
- Регистрация адаптеров.
- Создание application services.
- Управление жизненным циклом ресурсов.
- Корректное завершение приложения.
4. Политика кэша и повторных проверок
4.1. Уровни кэширования
Кэш	Что хранится	Начальный TTL
Discovery cache	Результаты поиска и категорий	6 часов
Card metadata cache	Метаданные Card и Variant	24 часа
Review cache	Review и состояние покрытия выборки	24 часа
Empty result cache	Подтверждённое отсутствие результатов	15 минут
Grouping cache	Результат группировки Variant	До изменения входных данных
Analysis cache	AnalysisResult	До изменения ключа анализа
Embedding cache	Embedding	До изменения модели или текста

Принятое допущение: значения TTL являются начальными настройками проекта, а не константами. Они хранятся в конфигурации.

Истечение TTL не приводит к удалению данных. Оно означает необходимость проверки актуальности.
4.2. Кэш поиска Card
Ключ discovery cache формируется из маркетплейса, типа входных данных, нормализованного значения запроса, режима сортировки, контекста источника и версии адаптера.

Кэш должен хранить упорядоченный список найденных Card, максимальную глубину сбора, признак окончания выдачи и время последнего успешного получения.

Запрос меньшего количества Card обслуживается из более полной сохранённой выдачи. Запрос большего количества требует досбора, если источник ещё не исчерпан.

Поисковые запросы и категории не объединяются в один ключ.
4.3. Условия использования Review cache
Повторный Run не обращается к сети, если одновременно выполняются условия:
- Card однозначно идентифицирована.
- TTL необходимых метаданных и Review не истёк.
- Сохранено достаточное количество Review либо источник подтверждённо исчерпан.
- Сохранённая выборка покрывает запрошенный режим сортировки.
- Область сбора Review совпадает с текущей.
- Не установлен режим принудительного обновления.
- Предыдущая загрузка необходимого диапазона завершилась успешно.
Наличие в БД некоторого количества Review само по себе не означает cache hit.
4.4. Матрица повторных запусков
Сценарий	Сеть	Анализ
Первый Run	Полный сбор в рамках лимитов	Новый
Повтор с идентичными параметрами и актуальным кэшем	Нет	Из кэша
Уменьшение лимита Review	Нет, если выборка покрыта	Для новой выборки
Увеличение лимита Review	Только недостающий диапазон	Новый
Увеличение лимита Card	Досбор Card при необходимости	Для новых Card
Изменение сортировки	Только если отсутствует требуемое покрытие	Новый при изменении выборки
Изменение минимального количества Review	Нет	Повторная проверка достаточности
Изменение весов скоринга	Нет	Пересчёт скоринга
Изменение порогов near-duplicates	Нет	Пересчёт соответствующего уровня
Изменение ML-модели	Нет запросов к маркетплейсу	Новые Embedding и анализ
Истечение TTL Review	Инкрементальное обновление	Только при изменении данных
Истечение TTL метаданных	Проверка Card и Variant	При изменении группировки
Принудительное обновление	Да	При изменении данных или параметров
Offline mode	Нет	Только по доступным данным

4.5. Инкрементальный сбор Review
Для каждой области сбора сохраняется checkpoint:
- Идентификатор Card или связанной области Review.
- Тип пагинации.
- Последний cursor.
- Последний успешно обработанный диапазон.
- Дата наиболее нового Review.
- Дата наиболее старого Review в покрытом диапазоне.
- Набор контрольных идентификаторов на границе выборки.
- Признак полного или частичного покрытия.
- Время последней успешной синхронизации.
При истечении TTL:
1. Запрашиваются наиболее новые Review, если источник поддерживает такую сортировку.
2. Новые Review записываются через upsert.
3. Изменившиеся Review получают новую ревизию.
4. Сбор продолжается до достижения подтверждённой границы предыдущего покрытия с настроенным диапазоном перекрытия.
5. При недостаточном количестве Review досбираются более старые страницы.
6. Checkpoint обновляется после успешной транзакции.
Остановка после первого знакомого Review запрещена: источник может изменить порядок выдачи или добавить Review с более старой датой.

Если источник не поддерживает стабильную пагинацию, выполняется ограниченная повторная выборка. Она не считается гарантированно полной.
4.6. Обновление и удаление Review
Review не удаляется автоматически при отсутствии в очередном ответе источника.

Причины отсутствия могут включать сортировку, изменение выдачи, лимит пагинации или недоступность части данных.

Состояние source_deleted устанавливается только при подтверждённом удалении. Изменение текста, рейтинга, даты или медиафиксируется новой ревизией Review.

Существующие Snapshot продолжают ссылаться на предыдущие ревизии.
4.7. Кэш результатов анализа
Ключ анализа включает:
snapshot_hash
algorithm_version
normalization_version
grouping_version
analysis_profile
analysis_config_hash
model_key


Snapshot фиксирует точный набор ревизий Review и версию ProductGroup.

Если исходные данные, настройки и версии совпадают, используется готовый AnalysisResult.

algorithm_version изменяется при изменении алгоритма, формулы, логики признаков или семантики результата.

Изменение пользовательских параметров, вынесенных в конфигурацию, отражается в analysis_config_hash.
4.8. Кэш Embedding
Логический ключ:
(text_hash, model)


Здесь model — неизменяемый model_key, включающий:
- Название модели.
- Ревизию модели.
- Размерность.
- Параметры pooling.
- Параметры токенизации и truncation.
- Режим нормализации.
Физический ключ PostgreSQL:
UNIQUE(text_hash, model_key)


Одинаковый нормализованный текст может использовать один Embedding независимо от маркетплейса, Card, Variant и Review.

Изменение весов скоринга не инвалидирует Embedding.

Пустые и недостаточно информативные тексты не отправляются в ML-модель.
4.9. Режимы работы с кэшем
Режим	Поведение
auto	Использование актуального кэша и необходимый досбор
refresh	Принудительная проверка данных в источнике
offline	Запрет всех сетевых запросов
reanalyze	Пересчёт анализа по сохранённому Snapshot без сбора

В offline mode отсутствующая ML-модель не загружается из сети. Семантический уровень получает статус недоступности.
4.10. Защита от параллельного обновления
Для каждой Card и области сбора допускается только один активный процесс записи checkpoint.

Используются PostgreSQL advisory locks либо эквивалентная транзакционно защищённая блокировка с гарантированным освобождением.

После получения блокировки CachePolicy выполняется повторно: другой процесс мог уже обновить данные.
5. Анализ отзывов — уровни и признаки
5.1. Общая схема анализа
Snapshot
Review одной ProductGroup

Уровень 1 — Statistics
Рейтинги, длина, даты, медиа, точные дубликаты

Уровень 2 — Near-duplicates
SimHash, MinHash, текстовые шаблоны

Уровень 3 — Semantic
Embedding cache, cosine similarity, кластеры

Scoring Engine
Score 0–100 · Evidence · Confidence · Ограничения

Уровни анализа подключаются независимо. Уровень 1 не требует ML-моделей. Уровень 2 не требует Embedding. Уровень 3 не изменяет результаты предыдущих уровней, а добавляет признаки.
5.2. Нормализация текста
Для Review сохраняются три представления:
Поле	Назначение
text_original	Исходный текст
text_normalized	Точное сравнение и семантический анализ
text_lexical	Near-duplicates

Последовательность нормализации:
1. Объединение содержательных полей Review в фиксированном порядке: основной текст, достоинства, недостатки.
2. Unicode-нормализация NFKC.
3. Декодирование HTML entities.
4. Удаление HTML-разметки.
5. Нормализация регистра.
6. Нормализация пробельных символов.
7. Удаление технических управляющих символов.
8. Формирование SHA-256.
Для text_lexical дополнительно выполняется настроенная обработка пунктуации и токенизация.

Запрещено удалять отрицания и преобразовывать разные модели товара в одинаковый текст.

Ответы продавцов не включаются в текст Review.

Пустой текст, отсутствующий текст и Review без комментария учитываются отдельно.
5.3. Уровень 1 — статистический анализ
Feature	Метод расчёта
text_length	Количество символов и токенов
mean_text_length	Средняя длина непустых Review
median_text_length	Медианная длина
short_review_ratio	Доля коротких непустых Review
empty_review_ratio	Доля Review без текста
five_star_ratio	Доля оценок 5 среди известных рейтингов
rating_distribution	Распределение рейтингов
rating_entropy	Энтропия распределения оценок
exact_duplicate_ratio	Доля информативных Review с повторяющимся text_hash
unique_text_ratio	Доля уникальных информативных текстов
reviews_per_day	Количество Review по календарным дням
burst_ratio	Доля Review в обнаруженных всплесках
max_daily_review_count	Максимальная дневная частота
photo_ratio	Доля Review с фото среди известных значений
video_ratio	Доля Review с видео среди известных значений

Высокая доля оценок 5 или коротких Review сама по себе не является достаточным основанием для подозрения.
5.4. Временной анализ
Review распределяются по календарным интервалам в настроенном часовом поясе анализа.

Используются:
- Дневные и недельные временные ряды.
- Rolling median.
- Median Absolute Deviation (MAD).
- Робастный z-score.
- Доля Review, относящихся к выявленным всплескам.
- Сочетание временных всплесков с повторением текстов или рейтингов.
Робастный z-score:
\[
z_i=\frac{0.6745(x_i-\operatorname{median}(x))}{MAD(x)}
\]

При нулевом MAD применяется отдельное конфигурируемое правило минимального абсолютного отклонения.

Временной признак недоступен, если отсутствуют достоверные даты, недостаточен наблюдаемый период или неизвестно покрытие временного диапазона.

При выборке, отсортированной по популярности, отсутствие Review за определённый день нельзя интерпретировать как отсутствие активности в этот день.
Пример временной аномалии
Иллюстративные данные, не результаты реальной проверки.Временной всплеск становится Evidence для анализа, но может объясняться акциями, сезонностью или задержкой публикации.
5.5. Уровень 2 — near-duplicates
Назначение: обнаружение текстов с небольшими лексическими различиями без тяжёлых моделей.

Пример:
Review	Текст
A	Отличный пылесос, мощный и удобный, рекомендую
B	Отличный пылесос, очень мощный и удобный, рекомендую
C	Хороший пылесос, мощный и удобный, рекомендую

Последовательность обработки:
1. Исключение пустых и недостаточно информативных текстов.
2. Формирование словесных и символьных n-grams.
3. Расчёт SimHash.
4. Расчёт MinHash.
5. Поиск кандидатов через LSH и бакеты SimHash.
6. Проверка кандидатов точной метрикой Jaccard.
7. Объединение совпадений в Cluster с ограничением внутреннего разброса.
8. Расчёт признаков размера, плотности и временной концентрации Cluster.
Начальные параметры:
Параметр	Значение
SimHash bits	64
Maximum Hamming distance	3
MinHash permutations	128
Jaccard threshold	0.80
Character n-gram	3
Minimum informative tokens	5
Minimum cluster size	2

MinHash и SimHash используются для поиска кандидатов, а не как единственное доказательство сходства.

Короткие шаблонные фразы «всё отлично», «спасибо», «рекомендую» не должны самостоятельно формировать сильный сигнал.
5.6. Уровень 3 — semantic
Назначение: поиск Review, близких по смыслу, но отличающихся формулировкой.

Последовательность:
1. Вычисление text_hash для каждого подходящего Review.
2. Запрос существующих Embedding из PostgreSQL.
3. Формирование батча отсутствующих текстов.
4. Получение Embedding через sentence-transformers.
5. Сохранение Embedding.
6. Поиск семантически близких Review.
7. Расчёт cosine similarity.
8. Кластеризация.
9. Сохранение Cluster и Evidence.
Используемая метрика:
\[
\operatorname{similarity}(a,b)=
\frac{a\cdot b}{\|a\|\|b\|}
\]

Принятое допущение: для ограниченной выборки одной ProductGroup используется exact similarity search и Agglomerative Clustering с complete linkage и cosine distance.

Такой подход ограничивает эффект цепочного объединения, когда A похож на B, B похож на C, но A существенно отличается от C.

pgvector поддерживает точный векторный поиск без обязательного использования приближённых индексов. 

GitHub

Начальные параметры:
Параметр	Значение
Cosine similarity threshold	0.88
Minimum cluster size	3
Embedding batch size	32
Minimum informative tokens	5
Maximum semantic reviews	1000

Все параметры конфигурируются. Порог 0.88 является стартовой эвристикой, а не подтверждённой границей подозрительности.

Если установленный вычислительный лимит превышен, применяется детерминированная подвыборка либо семантический уровень пропускается согласно конфигурации. Ограничение отражается в AnalysisResult.
5.7. Каталог признаков подозрительности
Группа	Feature	Интерпретация
Текстовые	exact_duplicate_ratio	Повторение одинаковых содержательных текстов
Текстовые	near_duplicate_ratio	Повторение текстовых шаблонов
Текстовые	semantic_cluster_ratio	Концентрация семантически похожих Review
Текстовые	short_review_ratio	Повышенная доля коротких сообщений
Текстовые	length_concentration	Необычная однородность длины
Рейтинговые	five_star_ratio	Концентрация максимальных оценок
Рейтинговые	rating_concentration	Низкое разнообразие рейтингов
Временные	burst_strength	Интенсивность всплеска
Временные	burst_ratio	Доля Review во всплесках
Комбинированные	duplicate_burst_ratio	Похожие тексты в одном временном диапазоне
Медиа	media_distribution	Распределение наличия фото и видео
Авторские	repeated_author_activity	Повторная активность доступного идентификатора автора
Авторские	author_temporal_concentration	Концентрация активности одного автора во времени

Диагностические признаки и признаки, участвующие в скоринге, разделяются конфигурацией.
5.8. Ограничения авторского анализа
author_id может отсутствовать, быть анонимизированным, нестабильным или изменяться между запросами.

Правила:
- author_id является nullable.
- Отображаемое имя не является уникальным идентификатором.
- Авторские идентификаторы разных маркетплейсов не сопоставляются.
- Отсутствие author_id не повышает скоринг.
- Авторские признаки включаются только для источников с подтверждённой пригодностью идентификаторов.
- Персональные профили авторов не создаются.
5.9. Ограничения анализа медиа
В текущем scope сохраняются признаки наличия и количество фотографий и видео.

Скачивание изображений, распознавание лиц, анализ содержимого фотографий и компьютерное зрение не реализуются.

Отсутствие медиа не является самостоятельным подозрительным признаком.
5.10. Формат результата Feature
Каждый Feature содержит:
Поле	Назначение
feature_code	Стабильный идентификатор
raw_value	Исходное измеренное значение
normalized_value	Значение от 0 до 1
sample_size	Количество наблюдений
availability	Доступность признака
quality_factor	Коэффициент качества данных
threshold	Применённый порог
evidence	Подтверждающие данные
limitations	Ограничения интерпретации

Недоступный Feature имеет значение null, а не ноль.
6. Структура проекта
6.1. Дерево репозитория
reviewlens/
│
├── .gitignore
├── .env.example
├── .python-version
├── pyproject.toml
├── uv.lock
├── compose.yaml.example
├── alembic.ini.example
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── .vscode/
│   ├── settings.json.example
│   └── launch.json.example
│
├── config/
│   ├── app.yaml.example
│   ├── database.yaml.example
│   ├── cache.yaml.example
│   ├── collection.yaml.example
│   ├── grouping.yaml.example
│   ├── analysis.yaml.example
│   ├── scoring.yaml.example
│   ├── models.yaml.example
│   ├── logging.yaml.example
│   └── marketplaces/
│       ├── wb.yaml.example
│       └── ozon.yaml.example
│
├── migrations/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│
├── src/
│   └── reviewlens/
│       ├── __init__.py
│       ├── __main__.py
│       ├── bootstrap.py
│       │
│       ├── config/
│       │   ├── loader.py
│       │   ├── schemas.py
│       │   └── hashing.py
│       │
│       ├── domain/
│       │   ├── entities/
│       │   │   ├── card.py
│       │   │   ├── variant.py
│       │   │   ├── product_group.py
│       │   │   ├── review.py
│       │   │   ├── job.py
│       │   │   ├── run.py
│       │   │   ├── snapshot.py
│       │   │   └── analysis_result.py
│       │   ├── value_objects.py
│       │   ├── enums.py
│       │   └── exceptions.py
│       │
│       ├── application/
│       │   ├── dto/
│       │   ├── ports/
│       │   │   ├── marketplace.py
│       │   │   ├── repositories.py
│       │   │   ├── unit_of_work.py
│       │   │   ├── embeddings.py
│       │   │   └── events.py
│       │   └── services/
│       │       ├── job_service.py
│       │       ├── analysis_service.py
│       │       └── result_query_service.py
│       │
│       ├── marketplaces/
│       │   ├── common/
│       │   │   ├── http_client.py
│       │   │   ├── browser_client.py
│       │   │   ├── rate_limiter.py
│       │   │   ├── pagination.py
│       │   │   └── url_parser.py
│       │   ├── wb/
│       │   │   ├── adapter.py
│       │   │   ├── client.py
│       │   │   ├── parser.py
│       │   │   ├── schemas.py
│       │   │   └── identity.py
│       │   ├── ozon/
│       │   │   ├── adapter.py
│       │   │   ├── client.py
│       │   │   ├── parser.py
│       │   │   ├── schemas.py
│       │   │   └── identity.py
│       │   └── synthetic/
│       │       └── adapter.py
│       │
│       ├── collectors/
│       │   ├── discovery.py
│       │   ├── card_collector.py
│       │   ├── review_collector.py
│       │   └── collection_plan.py
│       │
│       ├── normalization/
│       │   ├── cards.py
│       │   ├── variants.py
│       │   ├── reviews.py
│       │   ├── text.py
│       │   └── timestamps.py
│       │
│       ├── grouping/
│       │   ├── classifier.py
│       │   ├── resolver.py
│       │   ├── assignment.py
│       │   └── validation.py
│       │
│       ├── storage/
│       │   ├── database.py
│       │   ├── session.py
│       │   ├── models/
│       │   ├── repositories/
│       │   ├── unit_of_work.py
│       │   └── locks.py
│       │
│       ├── cache/
│       │   ├── policy.py
│       │   ├── keys.py
│       │   ├── checkpoints.py
│       │   └── service.py
│       │
│       ├── analysis/
│       │   ├── engine.py
│       │   ├── statistics.py
│       │   ├── temporal.py
│       │   ├── media.py
│       │   ├── authors.py
│       │   ├── features.py
│       │   ├── near_duplicates/
│       │   │   ├── simhash.py
│       │   │   ├── minhash.py
│       │   │   └── clustering.py
│       │   └── semantic/
│       │       ├── model_loader.py
│       │       ├── embedding_service.py
│       │       ├── similarity.py
│       │       └── clustering.py
│       │
│       ├── scoring/
│       │   ├── normalization.py
│       │   ├── review_scorer.py
│       │   ├── group_scorer.py
│       │   ├── card_scorer.py
│       │   ├── confidence.py
│       │   └── explanations.py
│       │
│       ├── orchestration/
│       │   ├── pipeline.py
│       │   ├── scheduler.py
│       │   ├── progress.py
│       │   └── cancellation.py
│       │
│       ├── reporting/
│       │   ├── builder.py
│       │   ├── html_exporter.py
│       │   ├── csv_exporter.py
│       │   ├── json_exporter.py
│       │   └── templates/
│       │
│       ├── observability/
│       │   ├── logging.py
│       │   ├── metrics.py
│       │   └── redaction.py
│       │
│       ├── cli/
│       │   ├── app.py
│       │   ├── doctor.py
│       │   ├── database.py
│       │   ├── collect.py
│       │   ├── analyze.py
│       │   ├── jobs.py
│       │   └── export.py
│       │
│       └── ui/
│           ├── app.py
│           ├── main_window.py
│           ├── controllers/
│           ├── viewmodels/
│           ├── workers/
│           ├── widgets/
│           ├── views/
│           └── resources/
│
├── tests/
│   ├── conftest.py
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   ├── regression/
│   ├── e2e/
│   ├── factories/
│   └── fixtures/
│
└── scripts/
    ├── setup.ps1
    ├── smoke_test.ps1
    └── reset_test_db.ps1


6.2. Назначение директорий
Директория	Содержимое
domain/	Независимая бизнес-модель
application/	Use cases, DTO, интерфейсы
marketplaces/	Адаптеры внешних источников
collectors/	Управление сбором
normalization/	Унификация данных
grouping/	Работа с Variant и ProductGroup
storage/	PostgreSQL и репозитории
cache/	Политика актуальности
analysis/	Извлечение признаков
scoring/	Скоринг и объяснения
orchestration/	Выполнение Job и Run
reporting/	Экспорт
observability/	Логи и метрики
cli/	Командный интерфейс
ui/	Desktop UI
migrations/	Изменения схемы PostgreSQL
tests/	Автоматические тесты
scripts/	PowerShell-команды разработки
config/	Шаблоны конфигурации

6.3. Локальные файлы вне Git
reviewlens/
├── .env
├── .venv/
├── compose.yaml
├── alembic.ini
├── config/
│   ├── app.yaml
│   ├── database.yaml
│   ├── cache.yaml
│   ├── collection.yaml
│   ├── grouping.yaml
│   ├── analysis.yaml
│   ├── scoring.yaml
│   ├── models.yaml
│   ├── logging.yaml
│   └── marketplaces/
│       ├── wb.yaml
│       └── ozon.yaml
└── var/
    ├── logs/
    ├── models/
    ├── reports/
    ├── diagnostics/
    ├── browser/
    ├── backups/
    └── tmp/


Принятое допущение: требование «только код и *.example» допускает служебные файлы сборки и контроля версий (pyproject.toml, uv.lock, .gitignore, CI-конфигурацию). Они необходимы для воспроизводимой разработки.

Реальные настройки, данные пользователей, дампы БД, логи, модели и отчёты не коммитятся.
7. Этапы реализации
7.1. Правила поэтапной разработки
Каждый этап заканчивается работоспособным состоянием проекта, самостоятельным smoke test, автоматическими тестами и Git-коммитом.

Следующий этап начинается после выполнения критериев предыдущего.

Все команды ниже — целевые контракты CLI, которые необходимо реализовать на соответствующем этапе. Они не являются командами уже существующего приложения.
7.2. Таблица этапов
№	Этап	Содержание	Команда проверки и ожидаемый результат	Зависимости
1	Каркас	Структура, конфигурация, domain, CLI, тесты, логирование	python -m reviewlens doctor — CONFIG OK, CORE OK	Нет
2	БД	Docker, PostgreSQL, pgvector, ORM, Alembic, репозитории, кэш	python -m reviewlens db smoke — подключение, запись, чтение, rollback и vector test успешны	1
3	WB	Поиск, Card, Variant, Review, grouping, нормализация, пагинация, первичный и повторный сбор	python -m reviewlens collect --marketplace wb --source synthetic — сохранены Card, Variant и Review	1–2
4	Статанализ	Snapshot, статистика, временные признаки, near-duplicates, скоринг	python -m reviewlens analyze --demo --profile standard — признаки, Cluster, Score и Evidence	1–3
5	Ozon	Второй адаптер, связанные SKU, сбор, grouping, контрактные тесты	python -m reviewlens collect --marketplace ozon --source synthetic — результат в общей модели данных	1–4
6	Оркестрация	Job, Run, параллельные пайплайны, cache policy, отмена, частичные результаты	python -m reviewlens run --demo --marketplace both --profile standard — завершены два пайплайна	1–5
7	Семантика	sentence-transformers, Embedding cache, pgvector, кластеры	python -m reviewlens analyze --demo --profile deep — Embedding, Cluster и semantic Evidence	1–6
8	UI	PySide6, формы, прогресс, таблицы, графики, история	python -m reviewlens ui — запуск окна и успешный demo Run	1–7
9	Отчёты	HTML, CSV, JSON, regression tests, итоговый smoke test	python -m reviewlens export --latest --format html — сформирован отчёт	1–8

7.3. Подробные критерии этапов
1

Каркас проекта

Реализовать конфигурацию, сущности, типизацию, composition root и базовый CLI.

Команды:

uv sync

python -m reviewlens doctor

python -m pytest tests/unit -q
Критерий: приложение запускается без БД и без сетевых запросов, невалидная конфигурация отклоняется.


2

PostgreSQL и storage

docker compose up -d postgres

alembic upgrade head

python -m reviewlens db smoke
Критерий: миграции применяются к чистой БД, работает pgvector, повторный upsert не создаёт дубликаты.


3

Wildberries

python -m reviewlens collect --marketplace wb --source synthetic

python -m reviewlens source check --marketplace wb
Критерий: тестовый источник собирается полностью; live-проверка отдельно подтверждает доступность разрешённого источника. Разные модели разделяются, размеры объединяются.


4

Статистический анализ

python -m reviewlens analyze --demo --profile standard
Критерий: искусственно созданные дубликаты и временные всплески обнаруживаются, недостаточная выборка не получает фиктивный Score.


5

Ozon

python -m reviewlens collect --marketplace ozon --source synthetic

python -m reviewlens source check --marketplace ozon
Критерий: общий пул отзывов связанных SKU не дублируется; используется тот же AnalysisEngine, что и для WB.


6

Оркестрация

python -m reviewlens run --demo --marketplace both --profile standard

Повторить ту же команду.
Критерий: WB и Ozon выполняются параллельно. Повторный Run выводит CACHE HIT и SOURCE_REQUESTS=0. Ошибка одного источника не уничтожает результат другого.


7

Семантический анализ

uv sync --group semantic

python -m reviewlens model prepare

python -m reviewlens analyze --demo --profile deep
Критерий: эмбеддинги сохраняются в БД, при повторе не вычисляются заново, семантические Cluster доступны для просмотра.


8

Desktop UI

uv sync --group semantic --group ui

python -m reviewlens ui
Критерий: интерфейс отзывчив, отображает прогресс, позволяет отменить Run и открыть историю анализов.


9

Отчёты и завершение

python -m reviewlens export --latest --format html

python -m pytest -q

ruff check .

mypy src
Критерий: отчёт формируется без сетевых запросов, все обязательные проверки проходят.


7.4. Git-контроль этапов
Этап	Git tag
Каркас	v0.1.0
БД	v0.2.0
WB	v0.3.0
Статанализ	v0.4.0
Ozon	v0.5.0
Оркестрация	v0.6.0
Семантика	v0.7.0
UI	v0.8.0
Отчёты	v1.0.0

Git tag создаётся только после прохождения критерия приёмки этапа.
8. Модель данных
8.1. Основные связи
Связи интерпретируются в рамках актуальной версии данных:
- Card содержит несколько Variant.
- Card содержит общий пул Review.
- Card содержит одну или несколько ProductGroup.
- ProductGroup содержит совместимые Variant.
- Review может ссылаться на Variant, но эта связь необязательна.
- Snapshot содержит конкретные ревизии Review.
- Один и тот же Review может входить в разные Snapshot.
- Один и тот же текст может использовать Embedding в нескольких Review.
- Job содержит один или несколько Run.
8.2. Сущность Card
Card представляет объединённую карточку маркетплейса, а не отдельный SKU.
Поле	Тип	Назначение
id	UUID	Внутренний идентификатор
marketplace	Enum	wb или ozon
external_card_id	Text	Идентификатор карточки у источника
identity_kind	Enum	native, derived, provisional
title	Text	Название
brand	Text, nullable	Бренд
category_external_id	Text, nullable	Категория
seller_external_id	Text, nullable	Продавец
canonical_url	Text	Каноническая ссылка
source_rating	Numeric, nullable	Рейтинг источника
source_review_count	Integer, nullable	Заявленное количество Review
metadata_version	Integer	Версия метаданных
active	Boolean	Актуальность Card
created_at	Timestamptz	Создание
updated_at	Timestamptz	Изменение
last_metadata_fetch_at	Timestamptz, nullable	Последняя проверка метаданных

Уникальность: (marketplace, external_card_id).

Приоритет имеет устойчивый идентификатор объединённой карточки, а не название товара.
8.3. Сущность Variant
Variant представляет конкретный товарный вариант, доступный в данных маркетплейса.
Поле	Тип	Назначение
id	UUID	Внутренний идентификатор
marketplace	Enum	Маркетплейс
external_variant_id	Text	SKU или составной идентификатор
card_id	UUID	Текущая принадлежность Card
external_product_id	Text, nullable	Идентификатор родительского товара
title	Text	Название Variant
brand	Text, nullable	Бренд
model_name	Text, nullable	Модель
manufacturer_code	Text, nullable	Артикул производителя
color	Text, nullable	Цвет
size	Text, nullable	Размер
attributes	JSONB	Характеристики
identity_granularity	Enum	Уровень детализации идентификатора
active	Boolean	Актуальность
created_at	Timestamptz	Создание
updated_at	Timestamptz	Изменение

Уникальность: (marketplace, external_variant_id).

WB nm_id не обязательно представляет самый мелкий уровень размера. Если источник предоставляет идентификаторы конкретных размеров, они учитываются в составном идентификаторе Variant.

Нельзя выдумывать идентификаторы размера, отсутствующие в источнике.
8.4. Сущность ProductGroup
ProductGroup — аналитическая группа совместимых Variant одной модели.
Поле	Тип	Назначение
id	UUID	Идентификатор группы
card_id	UUID	Родительская Card
group_key	Text	Устойчивая сигнатура группы
display_name	Text	Название модели
model_signature	JSONB	Нормализованные характеристики
grouping_revision_id	UUID	Версия группировки
grouping_confidence	Numeric	Надёжность группировки
grouping_status	Enum	confirmed, inferred, ambiguous
grouping_reasons	JSONB	Причины объединения или разделения

ProductGroup принадлежит одной Card. Между разными Card и маркетплейсами ProductGroup не объединяются.

Стабильный group_key используется для сопоставления групп между версиями. Физическая запись ProductGroup относится к конкретной ревизии группировки.
8.5. Сущность Review
Поле	Тип	Назначение
id	UUID	Внутренний идентификатор
marketplace	Enum	Маркетплейс
external_review_id	Text	Идентификатор Review
identity_quality	Enum	native, derived, ambiguous
card_id	UUID	Текущая принадлежность Card
variant_id	UUID, nullable	Известный Variant
current_revision_id	UUID	Текущая ревизия содержимого
first_seen_at	Timestamptz	Первое получение
last_seen_at	Timestamptz	Последнее получение
source_deleted	Boolean	Подтверждённое удаление

Уникальность: (marketplace, external_review_id) в пределах подтверждённой области уникальности идентификатора источника.

Если источник гарантирует уникальность Review только внутри определённой области, external_review_id формируется с её namespace.
8.6. Ревизия Review
Таблица review_revisions содержит неизменяемое аналитическое содержимое Review.
Поле	Тип
id	UUID
review_id	UUID
revision_number	Integer
card_id_at_collection	UUID
variant_id_at_collection	UUID, nullable
rating	Smallint, nullable
text_original	Text, nullable
text_normalized	Text, nullable
text_lexical	Text, nullable
text_hash	Text, nullable
author_key	Text, nullable
published_at	Timestamptz, nullable
source_updated_at	Timestamptz, nullable
has_photo	Boolean, nullable
photo_count	Integer, nullable
has_video	Boolean, nullable
video_count	Integer, nullable
verified_purchase	Boolean, nullable
content_hash	Text
normalization_version	Text
collected_at	Timestamptz

content_hash учитывает аналитически значимые поля, а не только текст.

Если повторный ответ источника содержит те же данные, новая ревизия не создаётся.
8.7. Сущность Job
Поле	Назначение
id	UUID
marketplaces	Выбранные маркетплейсы
input_type	query, product_url, category_url
input_value	Значение запроса
card_limit	Максимальное количество Card
review_limit	Максимальное количество Review на Card
min_reviews	Минимальное количество Review на ProductGroup
card_sort	Сортировка Card
review_sort	Сортировка Review
analysis_profile	Профиль анализа
cache_mode	Политика кэша
settings_snapshot	Разрешённые настройки без секретов
created_at	Дата создания

Job является неизменяемым описанием пользовательского задания.

Изменение параметров создаёт новый Job. Повторное выполнение того же Job создаёт новый Run.
8.8. Сущность Run
Поле	Назначение
id	UUID
job_id	Родительский Job
attempt_number	Номер попытки
status	Состояние выполнения
started_at	Время запуска
finished_at	Время завершения
algorithm_version	Версия алгоритма
effective_config_hash	Хэш фактически использованной конфигурации
progress_percent	Прогресс
metrics	Счётчики выполнения
error_summary	Описание ошибок
heartbeat_at	Признак активности

Для каждого сочетания Run и Card сохраняется отдельная запись run_cards.

Она содержит статус сбора, cache decision, количество Review, идентификаторы Snapshot, ошибки и ссылки на AnalysisResult.
8.9. Сущность Snapshot
Snapshot фиксирует данные, использованные в конкретном анализе.
Поле	Назначение
id	UUID
card_id	Card
product_group_id	ProductGroup или null для контекста Card
grouping_revision_id	Версия группировки
review_count	Количество Review
text_review_count	Количество непустых текстов
review_sort	Сортировка
selection_spec	Правила отбора
coverage_metadata	Покрытие выборки
snapshot_hash	Хэш точного набора ревизий
created_at	Дата создания

Связь с Review реализуется через таблицу snapshot_reviews, содержащую snapshot_id, review_revision_id, статус атрибуции и позицию в выборке.

Snapshot не изменяется после создания.
8.10. Сущность AnalysisResult
Поле	Назначение
id	UUID
snapshot_id	Входной Snapshot
scope	product_group или card
analysis_key	Ключ кэша
algorithm_version	Версия алгоритма
analysis_config_hash	Хэш настроек
analysis_profile	Профиль
score	Значение от 0 до 100 или null
score_level	Категория результата
confidence	Показатель достаточности данных
analysis_status	Статус анализа
feature_values	Измеренные признаки
explanations	Объяснения
limitations	Ограничения
created_at	Дата расчёта

Скоринг отдельных Review хранится в review_analysis_results.

Cluster хранится в analysis_clusters, а его участники — в cluster_members.
8.11. Сущность Embedding
Поле	Тип
id	UUID
text_hash	Text
model_key	Text
dimensions	Integer
embedding	Vector
created_at	Timestamptz

Уникальность: (text_hash, model_key).

Векторная размерность проверяется на соответствие зарегистрированной модели.
9. PostgreSQL и организация хранения
9.1. Таблицы
Таблица	Назначение
cards	Текущее состояние Card
card_aliases	Альтернативные идентификаторы и ссылки
card_metadata_revisions	История метаданных Card
variants	Текущее состояние Variant
variant_membership_history	История принадлежности Variant к Card
grouping_revisions	Версии группировки
product_groups	ProductGroup конкретной ревизии
product_group_variants	Состав ProductGroup
reviews	Идентичность и актуальное состояние Review
review_revisions	Неизменяемые данные Review
review_group_assignments	Атрибуция Review к ProductGroup
review_scopes	Области получения Review у источника
review_scope_members	Связь Review с областями получения
discovery_cache	Состояние кэша поиска
discovery_cache_items	Упорядоченные результаты поиска
collection_states	TTL и покрытие
collection_checkpoints	Позиции инкрементального сбора
jobs	Пользовательские задачи
runs	Попытки выполнения
run_cards	Результаты обработки Card внутри Run
snapshots	Неизменяемые аналитические выборки
snapshot_reviews	Состав Snapshot
analysis_results	Результаты анализа
run_analysis_results	Привязка результатов к Run, включая cache hit
card_analysis_groups	Групповые результаты, использованные в скоринге Card
review_analysis_results	Скоринг Review
analysis_clusters	Cluster
cluster_members	Участники Cluster
embedding_models	Зарегистрированные модели
embeddings	Векторный кэш
run_errors	Структурированные ошибки

9.2. Индексы
Таблица	Индекс
cards	Unique: marketplace, external_card_id
variants	Unique: marketplace, external_variant_id
variants	B-tree: card_id
reviews	Unique: marketplace, external_review_id
reviews	B-tree: card_id
reviews	B-tree: variant_id
review_revisions	Unique: review_id, revision_number
review_revisions	B-tree: text_hash
review_revisions	B-tree: card_id_at_collection, published_at
product_groups	Unique: grouping_revision_id, group_key
review_group_assignments	Unique: grouping_revision_id, review_revision_id
collection_states	Unique: область сбора, параметры покрытия
snapshots	Unique: snapshot_hash
snapshot_reviews	Unique: snapshot_id, review_revision_id
analysis_results	Unique: analysis_key
embeddings	Unique: text_hash, model_key
runs	B-tree: job_id, started_at
run_cards	Unique: run_id, card_id

Все внешние ключи, используемые в выборках и соединениях, индексируются.
9.3. Ограничения целостности
- Рейтинг Review находится в диапазоне 1–5 либо отсутствует.
- Score находится в диапазоне 0–100 либо отсутствует.
- confidence и quality_factor находятся в диапазоне 0–1.
- Количественные показатели неотрицательны.
- Variant и Card принадлежат одному маркетплейсу.
- ProductGroup и входящие в неё Variant относятся к одной Card в соответствующей ревизии группировки.
- Review не может быть одновременно назначен двум ProductGroup в одной ревизии группировки.
- Snapshot не изменяется после фиксации.
- Cluster содержит только Review из соответствующего Snapshot.
- Embedding соответствует зарегистрированной модели и размерности.
Проверки между несколькими таблицами реализуются составными внешними ключами, транзакционной валидацией или необходимыми DB constraints, а не только проверками UI.
9.4. Транзакции
Транзакция не удерживается во время HTTP-запроса или ML-inference.

Границы транзакций:
Операция	Атомарное содержимое
Сохранение Card	Card, Variant, история изменений
Сохранение страницы Review	Review, ревизии, связи, checkpoint
Перегруппировка	Ревизия группировки, ProductGroup, состав, атрибуция
Создание Snapshot	Snapshot и все ссылки на Review
Запись Embedding	Один батч векторов
Сохранение анализа	AnalysisResult, Feature, Cluster, Review scores

Checkpoint не может указывать на данные, которые ещё не сохранены.
9.5. Работа с pgvector
Принятое допущение: поле embedding использует тип vector без фиксированной размерности на уровне всей таблицы.

Размерность проверяется по embedding_models.

Это позволяет хранить в одном кэше Embedding разных моделей, не выполняя разрушительную миграцию при смене размерности.

Сравнение выполняется исключительно между векторами одного model_key.

В текущем scope применяется точный поиск среди Review одной ProductGroup. HNSW и IVFFlat не являются обязательными, поскольку размеры анализируемых выборок ограничены конфигурацией.
9.6. Миграции
Alembic является единственным механизмом изменения структуры БД.

Последовательность миграций:
Миграция	Содержание
0001_initial_schema	Базовые таблицы, расширение pgvector
0002_collection_cache	Области сбора, checkpoints, кэш
0003_grouping	ProductGroup и история Variant
0004_statistics	Snapshot, AnalysisResult, Feature и Cluster
0005_orchestration	Job, Run, ошибки
0006_embeddings	Модели и векторный кэш

Новые миграции добавляются без изменения уже применённых миграций.

Автоматическое создание таблиц через ORM при запуске приложения не используется.
9.7. Хранение истории
Исторические Run, Snapshot и AnalysisResult сохраняются независимо от TTL.

TTL не является политикой удаления.

Удаление истории, очистка неиспользуемых Embedding и обслуживание БД выполняются отдельными явно запущенными административными командами.
10. Конфигурация проекта
10.1. Приоритет настроек
От низшего приоритета к высшему:
YAML-конфигурация
        ↓
Переменные окружения и .env
        ↓
Параметры CLI / UI
        ↓
Валидированный JobSpec
        ↓
Неизменяемый RunContext


UI и CLI могут изменять только разрешённые пользовательские параметры.

Сетевые ограничения, allowlist хостов и параметры безопасности не переопределяются произвольным пользовательским вводом.
10.2. Конфигурационные файлы
Файл	Содержимое
app.yaml	Версия, режим запуска, пути
database.yaml	Pool size, timeout, параметры транзакций
cache.yaml	TTL, правила обновления
collection.yaml	Лимиты и пагинация
grouping.yaml	Правила ProductGroup
analysis.yaml	Профили, признаки, пороги
scoring.yaml	Веса, формулы преобразования, уровни
models.yaml	Названия и параметры ML-моделей
logging.yaml	Формат и ротация логов
marketplaces/wb.yaml	URL, endpoints, selectors, mapping WB
marketplaces/ozon.yaml	URL, endpoints, selectors, mapping Ozon
.env	Секреты и локальные параметры подключения

10.3. Начальные пользовательские лимиты
Ключ	Значение по умолчанию	Допустимый диапазон
card_limit	10	1–100
review_limit	200	1–5000
min_reviews	30	1–5000
max_semantic_reviews	1000	1–5000
max_parallel_marketplaces	2	1–2
max_parallel_cards	2	1–4
max_retries	2	0–5

Принятое допущение: card_limit применяется отдельно к каждому выбранному маркетплейсу.

При выборе обоих маркетплейсов и card_limit = 10 максимальный результат — 20 уникальных Card.

review_limit применяется ко всей Card, а не к каждому Variant и не к каждой ProductGroup.

Общий пул Review распределяется между ProductGroup. При недостаточном количестве отзывов отдельная ProductGroup не получает Score.
10.4. Схема конфигурации сбора
collection:
  limits:
    default_cards: 10
    max_cards: 100
    default_reviews: 200
    max_reviews: 5000
    default_min_reviews: 30
  concurrency:
    max_marketplaces: 2
    max_cards_per_marketplace: 2
  pagination:
    max_pages_per_scope: 100
    incremental_overlap_pages: 2
  sorting:
    default_card_sort: relevance
    default_review_sort: newest
  timeouts:
    connect_seconds: 10
    read_seconds: 30
  retry:
    max_attempts: 3
    base_delay_seconds: 2
    max_delay_seconds: 30


max_attempts включает первоначальную попытку. max_retries обозначает количество дополнительных попыток.
10.5. Схема конфигурации кэша
cache:
  default_mode: auto
  discovery_ttl_hours: 6
  card_metadata_ttl_hours: 24
  reviews_ttl_hours: 24
  empty_result_ttl_minutes: 15
  allow_stale_on_error: true
  stale_data_requires_warning: true
  analysis_cache_enabled: true
  embedding_cache_enabled: true


10.6. Схема конфигурации маркетплейса
marketplace:
  code: wb
  enabled: true
  adapter_version: "1.0.0"

source:
  mode: synthetic
  base_urls: {}
  endpoints: {}
  allowed_hosts: []
  selectors: {}
  field_mapping: {}
  pagination: {}
  supported_card_sorts: []
  supported_review_sorts: []

network:
  requests_per_second: 0.5
  max_concurrent_requests: 1
  connect_timeout_seconds: 10
  read_timeout_seconds: 30

browser:
  enabled: false
  headless: true
  navigation_timeout_seconds: 30


URL, endpoint и selectors намеренно не заполнены неподтверждёнными значениями.

Live-конфигурация активируется только после проверки конкретного разрешённого источника.

Частота запросов 0.5 RPS является консервативной локальной настройкой, а не разрешённым маркетплейсом лимитом. Фактическое ограничение не должно превышать установленное источником.
10.7. Схема конфигурации моделей
semantic:
  enabled: true
  model:
    name: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
    revision: REQUIRED_PINNED_REVISION
    dimensions: 384
    device: cpu
    normalize_embeddings: true
    batch_size: 32
    trust_remote_code: false
  clustering:
    method: agglomerative
    linkage: complete
    similarity_threshold: 0.88
    min_cluster_size: 3
  limits:
    max_reviews: 1000
    min_informative_tokens: 5


Значение REQUIRED_PINNED_REVISION является placeholder шаблона. Конкретная ревизия фиксируется до выполнения этапа 7.
10.8. Версионирование
Поле	Когда изменяется
app_version	Новый релиз приложения
algorithm_version	Изменение аналитической логики
normalization_version	Изменение нормализации
grouping_version	Изменение правил группировки
adapter_version	Изменение контракта источника
model_key	Изменение модели или параметров inference
schema_version	Изменение схемы БД через Alembic

10.9. Валидация конфигурации
Приложение не запускает Run при следующих ошибках:
- Отсутствуют обязательные поля.
- min_reviews превышает review_limit.
- Лимиты выходят за разрешённый диапазон.
- Веса скоринга отрицательные либо их сумма не соответствует заданному правилу нормализации.
- TTL имеет недопустимое значение.
- Модель не соответствует указанной размерности.
- Live-источник не содержит обязательных URL и mapping.
- Выбранный режим сортировки не поддерживается источником.
- Конфигурация содержит неизвестные обязательные для обработки параметры или опечатки в ключах.
Секреты исключаются из хэшей аналитической конфигурации и сохранённых настроек Run.
11. Сбор данных с маркетплейсов
11.1. Ограничение доступности источников
Критический блокер интеграции: официальные WB API и Ozon Seller API ориентированы на работу с данными продавцов и требуют соответствующего доступа. Их наличие не гарантирует получение произвольных отзывов по карточкам других продавцов. 

Wildberries Dev+2

Для реализации полного live-сбора необходимо отдельно подтвердить доступность разрешённого источника для каждого маркетплейса.

Архитектура не предполагает, что неофициальные endpoints стабильны, документированы или гарантированно доступны.

Проверка этого ограничения является частью этапов 3 и 5.
11.2. Допустимые режимы источника
Режим	Назначение
official	Документированный API в пределах предоставленного доступа
public	Разрешённое получение публично доступных данных
synthetic	Детерминированные искусственные данные
mock	Имитация ответов источника для тестов

Основная аналитическая логика одинакова для всех режимов.

Если live-доступ отсутствует, приложение явно сообщает об этом. Оно не подменяет реальные данные искусственными незаметно для пользователя.
11.3. Обработка типов входных данных
Тип	Правила
query	Запрос передаётся каждому выбранному маркетплейсу
product_url	Ссылка относится к одному конкретному маркетплейсу
category_url	Ссылка относится к одному конкретному маркетплейсу

Принятое допущение: выбор обоих маркетплейсов совместно с одной ссылкой на товар или категорию не допускается.

Одна ссылка не позволяет надёжно определить соответствующий товар или категорию другого маркетплейса.

UI ограничивает выбор маркетплейса согласно домену ссылки. CLI возвращает ошибку валидации при несовместимых параметрах.

Межмаркетплейсное сопоставление одинаковых товаров отсутствует.
11.4. Поиск Card
Последовательность:
1. Валидация входных параметров.
2. Проверка discovery cache.
3. Получение страницы выдачи.
4. Извлечение идентификаторов товара.
5. Разрешение объединённой идентичности Card.
6. Дедупликация по Card.
7. Сохранение порядка выдачи.
8. Повторение до достижения card_limit, окончания выдачи или технического лимита.
Если несколько Variant одной Card встречаются в поиске, они учитываются как одна Card.

При невозможности определить объединённую идентичность создаётся provisional Card с соответствующим предупреждением.
11.5. Особенности Wildberries
Для WB используются следующие уровни идентификации:
Идентификатор	Назначение
imt_id	Идентификатор объединённой Card
nm_id	Артикул конкретного товара
Идентификатор размера	Уточнение Variant при наличии

В документации WB imtId обозначает идентификатор объединённых карточек товаров. 

WB API

Правила адаптера:
- Ссылка на товар первоначально разрешается в идентификатор товара.
- Затем определяется соответствующий imt_id, если источник его предоставляет.
- Связанные nm_id сохраняются как Variant или родительские идентификаторы Variant.
- Review собираются по фактической области выдачи источника.
- Общий пул Review не загружается повторно для каждого Variant.
- Исходная принадлежность Review к nm_id или размеру сохраняется при наличии.
- Отсутствие imt_id не компенсируется объединением по одинаковому названию.
11.6. Особенности Ozon
Для Ozon Card представляет подтверждённую группу связанных SKU, использующих общий пул Review.

Приоритет идентификации:
1. Стабильный идентификатор объединённой группы, если он предоставляется источником.
2. Подтверждённые связи между SKU и сохранённые alias.
3. Provisional Card для отдельного SKU, если объединение не подтверждено.
Не используется хэш текущего списка SKU как единственная постоянная идентичность Card: добавление цвета или размера изменило бы такой ключ.

Для derived Card создаётся устойчивый внутренний ключ и сохраняются alias связанных SKU.

Объединение SKU по сходству названий не считается доказательством общей Card.
11.7. Область сбора Review
review_scope — технический идентификатор набора Review, возвращаемого источником.

Он может соответствовать:
- Всей Card.
- Отдельному SKU.
- Группе связанных SKU.
- Другой подтверждённой области выдачи источника.
Card и review_scope не отождествляются.

Если WB или Ozon возвращает одинаковые Review для нескольких SKU, Review записываются один раз, а их связь с областями сбора сохраняется в review_scope_members.

Checkpoint привязывается к области сбора, а не автоматически к каждому Variant.
11.8. Пагинация
Поддерживаемые стратегии определяются адаптером:
Стратегия	Параметры
offset	Offset и page size
cursor	Cursor продолжения
page	Номер страницы
timestamp	Временная граница

Условия завершения сбора:
- Достигнут лимит уникальных Review.
- Источник явно сообщил об окончании выдачи.
- Исчерпан лимит страниц.
- Cursor повторяется.
- Несколько страниц подряд не добавляют новых Review.
- Получена невосстановимая ошибка.
- Пользователь отменил Run.
Повторяющийся cursor и отсутствие новых Review являются признаком проблемы пагинации, а не подтверждением полного покрытия.
11.9. Сортировка
Сортировка Card:
Значение	Семантика
relevance	Порядок релевантности источника
popularity	Популярность по правилам источника
rating	Рейтинг по правилам источника
review_count	Количество Review

Сортировка Review:
Значение	Семантика
newest	Сначала новые
oldest	Сначала старые
most_helpful	Сначала полезные, если источник поддерживает
highest_rating	Сначала высокие оценки
lowest_rating	Сначала низкие оценки

Список реально доступных режимов возвращает get_capabilities().

Локальная сортировка сохранённой выборки не выдаётся за сортировку всей совокупности Review на маркетплейсе.

newest является предпочтительным режимом для временного анализа.
11.10. Сетевой клиент
Сетевой модуль обеспечивает единый HTTPX client pool, timeout, rate limiting, повтор запросов и контролируемое закрытие ресурсов.

Playwright используется только при необходимости обработки разрешённого публичного интерфейса с JavaScript.

Для решения CAPTCHA можно вывести ее польхователю.

При блокировке источника сбор прекращается с понятным статусом ошибки.
11.11. Дедупликация
Дедупликация идентичности Review и обнаружение одинаковых текстов — разные операции.
- Одинаковый external_review_id одного источника обозначает один Review.
- Разные external_review_id с одинаковым текстом являются разными Review.
- text_hash не используется как уникальный ключ Review.
- Совпадение текста не является основанием для удаления Review.
При отсутствии ID используется резервный fingerprint из доступных устойчивых полей и namespace источника.

Review с ненадёжной идентичностью отмечаются как derived или ambiguous. Неоднозначные совпадения не объединяются без достаточных оснований.
11.12. Контракт ответа адаптера
ReviewPage должна содержать:
Поле	Назначение
items	Полученные ReviewDTO
next_cursor	Следующая позиция
has_more	Наличие следующей страницы
source_total	Заявленное количество Review
review_scope	Область сбора
actual_sort	Фактическая сортировка
coverage	Подтверждённое покрытие
warnings	Проблемы качества
fetched_at	Время получения

Отсутствующее поле source_total не преобразуется в ноль.
12. Card, Variant и ProductGroup
12.1. Основной принцип
Физическое объединение товаров маркетплейсом не означает их аналитическую однородность.

В ReviewLens используются два уровня:
- Card — фактическое объединение маркетплейса.
- ProductGroup — аналитически совместимая группа Variant.
Отзывы разных размеров и цветов одной модели анализируются совместно.

Отзывы разных моделей анализируются раздельно, даже если принадлежат одной Card.
12.2. Случай A: размеры и цвета одной модели
Card #1001
Кроссовки модели Runner X

ProductGroup A — Runner X
Чёрные
Размер 40Variant

Чёрные
Размер 42Variant

Серые
Размер 41Variant



Review: 40 + 35 + 45
120 Review
Один Snapshot · один групповой Score

Различия только по размеру и цвету не создают отдельные ProductGroup.
12.3. Случай B: разные модели в одной Card
Card #2001
Объединённая карточка пылесосов
ProductGroup A
Вертикальный X10080
Review · Score A

ProductGroup B
Робот-пылесос R50060
Review · Score B


20 Review без достоверной атрибуции
Не включаются в анализ отдельных моделей
Всего 160 Review в Card. Два независимых групповых анализа.
Сходство текстов Review из разных ProductGroup не используется для внутригруппового скоринга.
12.4. Классификация характеристик Variant
Тип характеристики	Примеры	Правило
Вариативная	Цвет, размер одежды, размер обуви	Обычно не разделяет ProductGroup
Модельная	Серия, артикул производителя, модель	Разделяет при несовместимости
Категориальная	Тип товара, назначение	Разделяет при несовместимости
Условная	Объём памяти, мощность, объём упаковки	Определяется правилами категории
Неизвестная	Отсутствующие характеристики	Не доказывает совместимость

Правила категорий хранятся в grouping.yaml.

Например, размер обуви относится к вариативным характеристикам, а модель двигателя пылесоса — к модельным.
12.5. Приоритет доказательств группировки
Приоритет	Доказательство
1	Подтверждённая модель и артикул производителя
2	Совместимые структурированные характеристики
3	Подтверждённый тип товара
4	Извлечённое из названия обозначение модели
5	Нормализованное сходство названий
6	Дополнительные характеристики

Наличие общего imt_id или объединения SKU не считается доказательством одной модели.

Цена, рейтинг и тексты Review не используются как основные признаки идентичности товара.
12.6. Алгоритм группировки
1. Собрать доступные Variant Card.
2. Нормализовать категории, бренд, модель и характеристики.
3. Выделить вариативные и модельные параметры.
4. Сформировать VariantSignature.
5. Определить жёсткие конфликты между Variant.
6. Объединить Variant с достаточными доказательствами совместимости.
7. Исключить транзитивное объединение несовместимых моделей.
8. Создать ProductGroup.
9. Назначить статус и объяснение группировки.
10. Сохранить новую ревизию при изменении состава или правил.
Если Variant A совместим с B, а B совместим с C, наличие жёсткого конфликта A и C запрещает объединение всех трёх в одну ProductGroup.
12.7. Атрибуция Review
Ситуация	Правило
Review содержит известный variant_id	Назначить ProductGroup этого Variant
Review содержит достоверный идентификатор модели	Назначить единственную совместимую ProductGroup
Review без Variant, Card однородна	Назначить единственную ProductGroup
Review без Variant, Card содержит разные модели	unassigned
Variant неизвестен	unassigned
Источник содержит противоречивые данные	ambiguous
Принадлежность выводится только из текста Review	Не назначать автоматически

Review без достоверной атрибуции сохраняются в БД и отображаются в отдельном разделе UI.

Их запрещено распределять пропорционально между ProductGroup или копировать в каждую ProductGroup.
12.8. Надёжность группировки
Статус	Интерпретация
confirmed	Группировка подтверждена структурированными данными
inferred	Группировка выведена из совместимых характеристик
ambiguous	Недостаточно информации для надёжной группировки

При неоднозначности Variant выделяются в отдельные неразрешённые группы. Аналитический скоринг для таких групп блокируется либо помечается недостаточной надёжностью согласно конфигурации.

Политика по умолчанию — не объединять при недостатке доказательств.
12.9. Изменение состава Card
Маркетплейс может изменить объединение Variant.

При обнаружении изменения:
1. Обновляется текущее состояние Card.
2. Сохраняется история принадлежности Variant.
3. Формируется новая grouping_revision.
4. Повторно выполняется атрибуция доступных Review.
5. Формируются новые Snapshot.
6. Результаты предыдущих Run остаются неизменными.
Изменение Card не должно каскадно переписывать исторические результаты.
12.10. Критические инварианты
- Один Review учитывается не более одного раза внутри Snapshot.
- Одна ревизия Review принадлежит не более чем одной ProductGroup в рамках ревизии группировки.
- Разные модели не объединяются только из-за общей Card.
- Цвета и размеры одной подтверждённой модели анализируются совместно.
- Скоринг ProductGroup не использует Review другой ProductGroup.
- Неатрибутированные Review не влияют на Score конкретной модели.
13. Оркестрация и жизненный цикл Job
13.1. Общий пайплайн
Create Job
    │
Create Run
    │
Validate configuration
    │
    ├── WB pipeline
    │     ├── Discovery cache
    │     ├── Discover Card
    │     ├── Resolve Variant
    │     ├── Review cache decision
    │     ├── Collect / update Review
    │     ├── Normalize and persist
    │     ├── Resolve ProductGroup
    │     ├── Assign Review
    │     ├── Create Snapshot
    │     ├── Analysis cache decision
    │     └── Analyze / reuse result
    │
    └── Ozon pipeline
          └── Same application workflow
    │
Aggregate Card results
    │
Finalize Run
    │
Display results


При cache hit соответствующий сетевой этап пропускается.
13.2. Состояния Run
Состояние	Назначение
pending	Run создан
running	Выполнение
cancelling	Запрошена отмена
cancelled	Выполнение отменено
completed	Обработка завершена
partial	Получена часть запрошенных результатов
failed	Не удалось получить пригодные результаты
interrupted	Процесс завершился аварийно

Допустимые переходы:
pending → running
pending → cancelled

running → completed
running → partial
running → failed
running → cancelling
running → interrupted

cancelling → cancelled
cancelling → interrupted


Терминальные состояния не переходят обратно в running. Повторная попытка создаёт новый Run.
13.3. Состояния обработки Card
Состояние	Назначение
pending	Ожидает обработки
resolving	Идентификация Card
collecting	Сбор данных
normalizing	Нормализация
grouping	Формирование ProductGroup
analyzing	Анализ
completed	Результат получен
insufficient_data	Недостаточно Review
partial	Ограниченный результат
failed	Ошибка обработки
cancelled	Отмена

insufficient_data является корректным аналитическим исходом, а не технической ошибкой.
13.4. Параллельное выполнение
Используется один asyncio event loop для прикладного выполнения.

Параллелизм ограничивается на уровнях:
- Маркетплейс.
- Card.
- HTTP-запрос.
- DB connection pool.
- ML-inference.
WB и Ozon имеют независимые rate limiter и обработку ошибок.

Каждая конкурентная задача использует отдельную SQLAlchemy AsyncSession. Совместное использование одной сессии несколькими задачами запрещено.

Исключения одного маркетплейса изолируются внутри соответствующего пайплайна, чтобы не отменять автоматически второй маркетплейс.

CPU-bound анализ выполняется в выделенном ограниченном worker executor. Семантическая модель загружается один раз на процесс и используется через контролируемую очередь inference.
13.5. Политика запуска Job
Принятое допущение: приложение поддерживает один активный пользовательский Run одновременно.

Внутри Run обработка маркетплейсов и Card выполняется параллельно.

При попытке создать второй активный Run пользователь получает уведомление о необходимости завершить или отменить текущий.

Это ограничивает потребление памяти, конфликты кэша и сложность отладки.
13.6. Отмена выполнения
Отмена является кооперативной.

После запроса отмены:
1. Прекращается постановка новых задач.
2. Прерываются ожидающие сетевые операции.
3. Текущие короткие транзакции завершаются либо откатываются.
4. Тяжёлые вычисления завершаются на ближайшей безопасной границе батча.
5. Сохраняются уже полученные данные.
6. Run получает статус cancelled.
Отмена Run не удаляет успешно сохранённые Review, Embedding или AnalysisResult.
13.7. Восстановление после аварии
Run содержит heartbeat_at.

При запуске приложения проверяются записи running и cancelling, для которых отсутствует действующий владелец выполнения.

Устаревший heartbeat вместе с отсутствием активной блокировки является основанием перевести Run в interrupted.

Повторный Run использует успешно сохранённые checkpoints и результаты.

Автоматический запуск сетевого сбора после аварии без действия пользователя не выполняется.
13.8. Прогресс выполнения
ProgressEvent содержит:
Поле	Назначение
run_id	Идентификатор Run
marketplace	Источник
card_id	Обрабатываемая Card
stage	Этап
processed_cards	Обработанные Card
discovered_cards	Найденные Card
collected_reviews	Собранные Review
cache_hits	Попадания в кэш
progress_percent	Приблизительный прогресс
message	Краткое сообщение
timestamp	Время события

Если общий объём неизвестен, UI показывает indeterminate progress вместо фиктивной точности.
13.9. Правила итогового статуса Run
Результат	Статус
Все доступные Card обработаны	completed
Часть Card не обработана	partial
Один маркетплейс завершился ошибкой, второй успешно	partial
Источник недоступен, но использован устаревший кэш	partial
Все источники успешно вернули пустой результат	completed
Все операции завершились техническими ошибками	failed
Пользователь остановил выполнение	cancelled

Недостаточное число Review не переводит весь Run в failed.
14. Скоринг и объяснимость
14.1. Назначение скоринга
Score — эвристическая числовая оценка выраженности обнаруженных подозрительных паттернов в пределах конкретного Snapshot.

Score не является:
- Вероятностью накрутки.
- Процентом недостоверных Review.
- Оценкой честности продавца.
- Вердиктом о подлинности Review.
- Результатом обученного классификатора мошенничества.
Значение 80/100 означает высокую выраженность учитываемых алгоритмом паттернов, а не вероятность накрутки 80%.
14.2. Уровни скоринга
Уровень	Назначение
Review Score	Выраженность паттернов отдельного Review в контексте ProductGroup
ProductGroup Score	Выраженность паттернов среди Review одной модели
Card Score	Максимальный доступный групповой Score внутри Card

Review Score и ProductGroup Score вычисляются по разным наборам признаков.

ProductGroup Score не является простым средним арифметическим Review Score.
14.3. Нормализация Feature
Для признака, выраженность которого растёт при увеличении значения, применяется нормализация:
\[
s_i=\operatorname{clip}
\left(
\frac{x_i-l_i}{h_i-l_i},0,1
\right)
\]

где:
- \(x_i\) — измеренное значение Feature;
- \(l_i\) — нижний порог;
- \(h_i\) — верхний порог;
- \(s_i\) — нормализованный Feature.
Пороги задаются в scoring.yaml.

Значение ниже нижнего порога даёт 0, выше верхнего — 1.

Для нестандартных признаков допускаются отдельные детерминированные функции нормализации, версионируемые через algorithm_version.
14.4. Начальные пороги Feature
Feature	Нижний порог	Верхний порог
exact_duplicate_ratio	0.05	0.35
near_duplicate_ratio	0.10	0.45
semantic_cluster_ratio	0.15	0.50
short_review_ratio	0.30	0.80
five_star_ratio	0.85	1.00
burst_strength	3.5	10.0
burst_ratio	0.15	0.60
duplicate_burst_ratio	0.05	0.35

Принятое допущение: пороги являются первоначальными инженерными эвристиками. Они не прошли калибровку на размеченном датасете реальных накруток.

Их назначение — обеспечить воспроизводимую реализацию, тестируемость и возможность настройки.
14.5. Группы скоринга
Коррелирующие признаки объединяются в семьи, чтобы один и тот же паттерн не учитывался многократно.
Семья	Признаки
text_similarity	Exact duplicates, near-duplicates, semantic clusters
text_form	Длина, краткость, однообразие текста
temporal	Всплески и их интенсивность
rating	Концентрация рейтингов
combined	Сходство текстов, сконцентрированное во времени
author	Достоверно измеримые авторские паттерны
media	Дополнительные медиа-признаки

Внутри text_similarity используется максимальное нормализованное значение доступных признаков с учётом качества данных.

Поэтому Review, одновременно обнаруженный через exact duplicates, MinHash и semantic similarity, не формирует тройной вклад.

Комбинированные признаки имеют ограниченный отдельный вес.
14.6. Начальные веса ProductGroup Score
Семья	Вес
text_similarity	0.35
temporal	0.25
combined	0.20
text_form	0.10
rating	0.05
author	0.05
media	0.00
Сумма	1.00

Распределение весов
Сходство текстов

35%




Временные паттерны

25%




Комбинированные

20%




Форма текста

10%




Рейтинги

5%




Авторские

5%




Медиа

0%




Начальная конфигурация эвристического скоринга. Не статистически обученные коэффициенты.
Медиа-признаки по умолчанию являются диагностическими.

Авторские признаки участвуют в скоринге только при достаточной надёжности идентификаторов.
14.7. Формула ProductGroup Score
Для каждой семьи признаков определяются:
- \(w_i\) — настроенный вес.
- \(s_i\) — нормализованная выраженность.
- \(q_i\) — качество и доступность данных от 0 до 1.
Итоговый Score:
\[
S=100\cdot
\frac{\sum_i w_iq_is_i}
{\sum_i w_iq_i}
\]

Если знаменатель равен нулю или не достигнут минимальный уровень покрытия признаков, Score отсутствует.

Покрытие признаков:
\[
C_{\mathrm{features}}=
\frac{\sum_i w_iq_i}
{\sum_i w_i}
\]

Отсутствующий признак получает \(q_i=0\), а не искусственное значение подозрительности.
14.8. Confidence
confidence отражает достаточность и пригодность данных для интерпретации Score.

Он не является вероятностью правильности результата.

Используемые компоненты:
Компонент	Назначение
sample_factor	Достаточность размера выборки
feature_coverage	Доступность признаков
grouping_confidence	Надёжность определения ProductGroup
attribution_factor	Надёжность принадлежности Review
source_quality_factor	Полнота и качество сбора

Формула:
\[
C=C_{\mathrm{sample}}
\cdot C_{\mathrm{features}}
\cdot C_{\mathrm{grouping}}
\cdot C_{\mathrm{attribution}}
\cdot C_{\mathrm{source}}
\]

Начальная целевая выборка для sample_factor — 100 Review:
\[
C_{\mathrm{sample}}=
\min\left(1,\frac{n}{100}\right)
\]

Значение 100 является конфигурационным параметром.
14.9. Условия расчёта Score
ProductGroup Score рассчитывается при выполнении всех условий:
- Количество атрибутированных Review не меньше min_reviews.
- ProductGroup пригодна для анализа.
- Покрытие доступных весов не ниже min_feature_coverage.
- Доступно достаточное количество независимых семейств признаков.
- Достигнут минимальный confidence.
Начальные значения:
Параметр	Значение
min_feature_coverage	0.50
min_independent_feature_groups	2
min_confidence	0.20
target_sample_size	100

При нарушении условий возвращается score = null, статус insufficient_data и объяснение.
14.10. Интерпретация Score
Диапазон	Категория	Отображаемый текст
0–24	low	Слабая выраженность паттернов
25–49	moderate	Умеренная выраженность паттернов
50–74	elevated	Повышенная выраженность паттернов
75–100	high	Высокая выраженность паттернов
null	insufficient_data	Недостаточно данных

Границы являются конфигурационными.

Низкий Score не означает отсутствие накрутки. Высокий Score не подтверждает её наличие.
14.11. Review Score
Начальные веса отдельных Review:
Семья	Вес
Принадлежность к информативному Cluster	0.45
Принадлежность к временному всплеску	0.20
Сходство текста и близость времени публикации	0.25
Надёжно установленная повторная авторская активность	0.10

Rating и наличие медиа отображаются как контекст, но по умолчанию не повышают Review Score самостоятельно.

Review Score рассчитывается только в контексте пригодного для анализа Snapshot.

Одинаковый Review может получить разные результаты в разных Snapshot при изменении состава выборки.
14.12. Card Score
Если Card содержит одну ProductGroup, Card Score равен её Score.

Если Card содержит несколько ProductGroup:
\[
S_{\mathrm{Card}}=\max(S_1,S_2,\ldots,S_n)
\]

Учитываются только ProductGroup с доступным Score.

Принятое допущение: используется максимальный групповой Score, а не среднее значение. Это предотвращает маскировку выраженного паттерна одной модели большим количеством Review другой модели.

В UI обязательно указываются:
- Метод агрегации: max_group_score.
- ProductGroup, определившая Card Score.
- Количество ProductGroup.
- Количество успешно проанализированных групп.
- Количество Review без атрибуции.
- Ограничения покрытия.
Confidence Card Score относится к ProductGroup, определившей максимальное значение. Покрытие всей Card отображается отдельно.

При отсутствии пригодных групп Card Score равен null.
14.13. Пример расчёта
Пусть ProductGroup содержит 200 Review. Все используемые семейства, кроме авторских, доступны с коэффициентом качества 1.
Расчётный Score75.8
/ 100
Высокая выраженность паттернов



Пример нормализованных значений. Изменение ползунков демонстрирует влияние признаков на Score.Сходство текстов

0.90



Вес: 35% · Вклад: 33.2 балла
Временные паттерны

0.70



Вес: 25% · Вклад: 18.4 балла
Комбинированные

0.80



Вес: 20% · Вклад: 16.8 балла
Форма текста

0.40



Вес: 10% · Вклад: 4.2 балла
Рейтинги

0.60



Вес: 5% · Вклад: 3.2 балла

Авторские признаки недоступны
Исключены

Покрытие весов
95%

Сбросить пример
Результат при начальных значениях составляет 75.8/100.

Высокая выраженность объясняется сочетанием текстового сходства, временных всплесков и концентрации похожих Review в одном временном диапазоне.
14.14. Формирование Evidence
Каждое объяснение содержит:
Поле	Назначение
feature_code	Идентификатор признака
reason_code	Идентификатор причины
message	Текст объяснения
observed_value	Наблюдаемое значение
threshold_value	Применённый порог
sample_size	Размер выборки
score_contribution	Вклад в Score
review_ids	Связанные Review
cluster_ids	Связанные Cluster
time_range	Временной интервал
limitations	Ограничения

Пример:
В выборке из 200 Review обнаружено 46 отзывов, входящих в группы похожих содержательных текстов. Часть этих Review опубликована в одном временном диапазоне. Паттерн может иметь как естественные, так и искусственные причины.

Шаблоны объяснений детерминированы. Внешние LLM для формирования Evidence не используются.
14.15. Профили анализа
Профиль	Statistics	Near-duplicates	Semantic
fast	Да	Нет	Нет
standard	Да	Да	Нет
deep	Да	Да	Да

Профиль по умолчанию — standard.

Для каждого профиля фиксируются собственные доступные семейства, веса и параметры покрытия.

Score разных профилей не считается напрямую сопоставимым без оговорки. UI всегда отображает профиль анализа.

При ошибке semantic-профиля сохраняются доступные результаты предыдущих уровней, но профиль помечается как неполный. Нельзя незаметно выдать standard за успешно выполненный deep.
15. Desktop UI
15.1. Архитектура интерфейса
Используется PySide6 с подходом MVVM-подобного разделения.
Слой	Ответственность
View	Виджеты, таблицы, графики
ViewModel	Состояние отображения
Controller	Обработка действий пользователя
Worker	Выполнение прикладных операций вне GUI thread
Application Service	Бизнес-операции

Главный GUI thread отвечает только за отображение и обработку событий.

Прикладной asyncio event loop работает в отдельном worker thread. Прогресс и результаты передаются через Qt signals.

Изменение UI из фонового потока запрещено. Такой подход соответствует модели работы QThread и потоковой принадлежности Qt-объектов. 

Qt for Python

15.2. Экраны
Экран	Назначение
Новая проверка	Настройка Job
Выполнение	Прогресс Run
Результаты	Список Card и Score
Детализация Card	ProductGroup и качество данных
Детализация ProductGroup	Признаки, Review, Cluster
Временной анализ	Графики активности
История	Предыдущие Job и Run
Настройки	Разрешённые параметры
Диагностика	БД, модель, источники, ошибки

15.3. Экран новой проверки
ReviewLens

Макет интерфейса

Новая проверка
Маркетплейс
WB

Ozon

Оба

Тип входных данных
Поисковый запрос

Ссылка на товар

Ссылка на категорию


Card (N)

Review (M)

Минимум Review


Сортировка ReviewСначала новые
Профиль анализа
FastStandardDeep

Режим кэшаАвтоматически

Максимум Card
20

Максимум Review в выборках
4 000

 Скопировать параметры JobИнтерактивный прототип формы. Не выполняет сетевой сбор. В реализованном приложении основное действие — «Запустить проверку».
Дополнительно реализуется отдельный выбор card_sort, список которого зависит от возможностей источника.
15.4. Экран выполнения
Отображает:
- Общий прогресс Run.
- Независимый прогресс WB и Ozon.
- Текущую Card.
- Этап обработки.
- Количество собранных Review.
- Количество сетевых запросов.
- Cache hit и cache miss.
- Предупреждения и ошибки.
- Кнопку отмены.
UI не блокируется во время сбора и анализа.
15.5. Экран результатов
Иллюстративный вид таблицы:
Результаты проверки

Завершено

Card4

Review680

ProductGroup5


Card	Review	Score
Наушники X100 WB	200	82/100
Наушники A20 Ozon	200	56/100
Наушники M5 WB	200	18/100
Наушники Z2 Ozon	80	Н/Д

Искусственные данные. Score отражает выраженность паттернов, а не вероятность накрутки.
Фильтрация поддерживается по маркетплейсу, Score, confidence, статусу группировки и статусу анализа.

Сортировка по Score располагает записи null отдельно.
15.6. Экран детализации Card
Содержит метаданные Card, список Variant, структуру ProductGroup, причины группировки, общий пул Review, количество неатрибутированных Review и Card Score.

Если Card содержит разные модели, отображается предупреждение:
Карточка содержит несколько моделей товара. Отзывы анализируются раздельно. Общий Score карточки соответствует максимальному доступному групповому Score.

15.7. Экран ProductGroup
Пример детализации ProductGroupНаушники X100
WB · 200 Review · standardВыраженность паттернов82/100

Достаточность данных0.81



Основные причины
Повторяющиеся тексты

+30




Временные всплески

+24




Концентрация похожих отзывов

+20




Дополнительные признаки

+8





Распределение оценок
5


172


4


16


3


6


2


4


1


2


Иллюстративные данные. Авторские признаки не использовались.
Обязательные вкладки: обзор, Review, Cluster, временная активность, признаки и ограничения.
15.8. Таблица Review
Колонка	Содержимое
Дата	Дата публикации
Рейтинг	Оценка
Текст	Исходный текст Review
Variant	Известный вариант товара
Медиа	Наличие фото и видео
Score	Review Score
Cluster	Принадлежность к Cluster
Причины	Краткие Evidence

Таблица поддерживает пагинацию и сортировку.

Исходный текст сохраняется без аналитических преобразований для отображения пользователю.
15.9. Экран Cluster
Каждый Cluster содержит тип сходства, число участников, наиболее репрезентативный Review, диапазон дат, распределение рейтингов, минимальное и среднее сходство участников.

Пользователь может открыть все Review конкретного Cluster.

Cluster представляет сходство текстов, а не группу доказанно связанных авторов.
15.10. История проверок
История содержит Job, Run, параметры запуска, дату, профиль, algorithm_version, состояние и агрегированные результаты.

Доступные действия:
- Открыть сохранённый результат.
- Повторить Job.
- Обновить данные.
- Пересчитать сохранённый Snapshot.
- Экспортировать отчёт.
История не требует повторного обращения к маркетплейсам.
16. Обработка ошибок и отказоустойчивость
16.1. Иерархия ошибок
Ошибка	Назначение
ConfigurationError	Некорректная конфигурация
ValidationError	Некорректные параметры Job
DatabaseUnavailableError	БД недоступна
SourceUnavailableError	Источник недоступен
SourceAccessDeniedError	Доступ запрещён
RateLimitError	Ограничение частоты запросов
SourceSchemaChangedError	Изменение ответа источника
PaginationError	Нарушение пагинации
UnsupportedOperationError	Операция не поддерживается
NormalizationError	Ошибка преобразования
GroupingError	Ошибка группировки
InsufficientDataError	Недостаточно данных
ModelUnavailableError	ML-модель недоступна
EmbeddingError	Ошибка получения Embedding
AnalysisError	Ошибка анализа
ExportError	Ошибка экспорта
CancellationError	Отмена операции

16.2. Политика повторных запросов
Ситуация	Действие
Timeout	Ограниченный retry
Ошибка подключения	Ограниченный retry
HTTP 429	Учитывать Retry-After, снижать частоту
HTTP 500–599	Retry для временных ошибок
HTTP 400	Без retry, проверка параметров
HTTP 401–403	Прекращение операции, диагностика доступа
HTTP 404	Уточнение статуса ресурса
CAPTCHA	Прекращение сбора
Изменение схемы JSON	Ошибка адаптера
Повтор cursor	Прекращение пагинации

Backoff:
\[
delay=\min(delay_{\max},delay_{\mathrm{base}}\cdot2^k)+jitter
\]

Количество попыток и задержки задаются конфигурацией.
16.3. Частичный результат
Ошибка отдельной Card не отменяет обработку остальных Card.

Ошибка WB не отменяет Ozon и наоборот.

Если доступен устаревший кэш и включён allow_stale_on_error, анализ выполняется по сохранённым данным с обязательным предупреждением об их возрасте.

Устаревший кэш не представляется как актуальная выборка.
16.4. Ошибки отдельных Review
Если обязательное поле Review отсутствует:
- Запись проверяется по правилам адаптера.
- Допустимые отсутствующие поля сохраняются как null.
- Некорректная запись пропускается с диагностическим событием.
- Количество пропущенных записей учитывается в метриках.
- При превышении допустимой доли ошибок страница получает статус частичной или неуспешной обработки.
Порог допустимой доли ошибок хранится в конфигурации.
16.5. Недоступность семантической модели
При ошибке загрузки или inference:
- Существующие Embedding сохраняются.
- Уровни 1 и 2 остаются доступными.
- Семантический уровень помечается недоступным.
- AnalysisResult содержит фактически выполненные уровни.
- Run получает соответствующий частичный статус.
16.6. Формат ошибки
Каждая сохраняемая ошибка содержит error_code, run_id, marketplace, card_id, stage, retryable, message, timestamp и безопасный технический контекст.

UI отображает краткое сообщение. Подробности доступны через экран диагностики.

Секреты, содержимое токенов и персональные данные не включаются в сообщения ошибок.
17. Тестирование
17.1. Стратегия
Основной набор тестов выполняется без сетевого доступа к маркетплейсам.

Live smoke tests выделяются отдельно, поскольку доступность внешнего источника не контролируется проектом.
Вид тестирования	Назначение
Unit	Изолированные алгоритмы
Integration	PostgreSQL, репозитории, миграции
Contract	Соответствие адаптеров общему интерфейсу
Regression	Стабильность исправлений и результатов
E2E	Полный Run
Live smoke	Фактическая доступность источника
UI smoke	Запуск UI и выполнение основных сценариев

17.2. Unit tests
Обязательные области:
Компонент	Проверки
Config	Валидация, приоритет, хэши
Domain	Инварианты и состояния
Normalization	Unicode, пустые значения, даты
Identity	Стабильность ключей
Grouping	Совместимость и конфликты Variant
Assignment	Принадлежность Review
CachePolicy	TTL, лимиты, сортировка
Statistics	Распределения, пропуски, деление на ноль
Temporal	Всплески, недостаточный период
Near-duplicates	Похожий и различный текст
Scoring	Границы, веса, отсутствие признаков
Explanations	Соответствие Evidence результату

17.3. Integration tests
Используется отдельная PostgreSQL, не содержащая рабочих пользовательских данных.

Обязательные проверки:
- Применение миграций к пустой БД.
- Повторная запись Card, Variant и Review.
- Сохранение ревизий Review.
- Rollback транзакции.
- Атомарное обновление checkpoint.
- Сохранение и чтение Embedding.
- Уникальные ограничения.
- Параллельный cache hit.
- Неизменяемость Snapshot.
- Сохранение исторического AnalysisResult после обновления Review.
Тесты PostgreSQL не подменяются SQLite.
17.4. Контрактные тесты адаптеров
Одинаковый набор тестов применяется к WildberriesAdapter и OzonAdapter.

Проверяются типы DTO, обязательные поля, пагинация, отсутствующие поля, дубликаты, ограничения сортировки, ошибки доступа, неправильные URL и изменение схемы ответа.

Тесты используют HTTP mocking и синтетические ответы.
17.5. Синтетические датасеты
Датасет	Содержимое	Ожидаемый результат
diverse_reviews	Разнообразные тексты и даты	Низкая выраженность текстовых паттернов
exact_duplicates	Группы одинаковых текстов	Exact duplicate Feature
near_duplicates	Незначительно изменённые тексты	Near-duplicate Cluster
semantic_paraphrases	Перефразированные высказывания	Семантический Cluster
temporal_burst	Временная концентрация	Temporal Evidence
short_common_reviews	Общие короткие фразы	Отсутствие сильного текстового сигнала
mixed_models	Разные модели в общей Card	Раздельные ProductGroup
size_color_variants	Размеры и цвета одной модели	Одна ProductGroup
unknown_variant	Review без атрибуции	unassigned
missing_author	Отсутствующие author_id	Недоступные авторские признаки
partial_collection	Оборванная пагинация	Частичное покрытие
insufficient_reviews	Малая выборка	Score отсутствует

Синтетические данные генерируются Python-фабриками с фиксированным seed. Реальные выгрузки Review не коммитятся.
17.6. Критические regression tests модели Card
Тест	Условие успешности
test_merge_size_variants	Размеры одной модели объединены
test_merge_color_variants	Цвета одной модели объединены
test_split_different_models	Разные модели разделены
test_prevent_transitive_merge	Несовместимые Variant не объединены через посредника
test_unassigned_reviews	Неизвестные Review не копируются в группы
test_shared_review_pool	Общий пул Review не дублируется
test_review_revision_history	Старый Snapshot не изменяется
test_card_regrouping_history	Перегруппировка не переписывает прошлый анализ
test_missing_variant_metadata	Необоснованное объединение не выполняется

17.7. Критические тесты кэша
Тест	Условие успешности
test_fresh_cache_no_network	Ноль сетевых запросов
test_expired_cache_incremental	Сбор нового диапазона
test_increase_review_limit	Досбор недостающего
test_decrease_review_limit	Без сети
test_sort_coverage_mismatch	Корректный cache miss
test_algorithm_version_change	Пересчёт без сбора
test_model_revision_change	Новые Embedding
test_embedding_cache_hit	Ноль повторных вызовов модели
test_cancel_checkpoint_integrity	Нет потери checkpoint
test_offline_no_network	Любая сетевая операция запрещена

17.8. Проверка скоринга
Обязательные инварианты:
- Score находится в пределах 0–100.
- Confidence находится в пределах 0–1.
- null не превращается в нулевой Score.
- Повторный анализ одного Snapshot и конфигурации воспроизводим.
- Недоступный Feature не повышает Score самостоятельно.
- Коррелирующие признаки не суммируются без ограничения.
- Сумма вкладов Evidence соответствует итоговой формуле с учётом округления.
- Высокая доля оценок 5 сама по себе не создаёт высокий Score.
- Текст UI не утверждает факт накрутки.
Для ML-результатов допускается конфигурируемая численная погрешность. Regression tests не должны требовать побитового совпадения floating-point вычислений на разных CPU.
17.9. Команды тестирования
Команда	Назначение
pytest tests/unit -q	Unit
pytest tests/integration -q	PostgreSQL
pytest tests/contract -q	Адаптеры
pytest tests/regression -q	Регрессии
pytest tests/e2e -q	Полный Run
pytest -m live -q	Явный запуск live-проверок
pytest -q	Основной набор
ruff check .	Линтинг
ruff format --check .	Форматирование
mypy src	Типизация

Обычный pytest -q исключает тесты с маркером live.
17.10. CI
GitHub Actions выполняет:
1. Установку зафиксированной версии Python.
2. Установку зависимостей из lock-файла.
3. Ruff.
4. mypy.
5. Unit tests.
6. Запуск тестовой PostgreSQL с pgvector.
7. Применение миграций.
8. Integration и contract tests.
9. Regression и доступные E2E tests.
По умолчанию CI не обращается к маркетплейсам и не использует рабочие секреты.
18. Логирование и диагностика
18.1. Формат логов
Используется стандартный Python logging со структурированным JSON-форматом для файлов и читаемым форматом для консоли.

Поля события:
Поле	Назначение
timestamp	UTC-время
level	Уровень
logger	Модуль
event	Тип события
run_id	Run
job_id	Job
marketplace	Маркетплейс
card_id	Card
stage	Этап
duration_ms	Длительность
message	Сообщение
error_code	Код ошибки

18.2. Уровни логирования
Уровень	Назначение
DEBUG	Диагностика алгоритмов
INFO	Состояния Run, количество данных, cache hit
WARNING	Частичные данные и ограничения
ERROR	Ошибка операции
CRITICAL	Невозможность продолжать работу приложения

Уровень по умолчанию — INFO.
18.3. Файлы логов
var/logs/
├── app.log
├── errors.log
└── runs/
    └── <run_id>.log


Начальные параметры ротации: 10 MB на файл, 5 архивных файлов.

Лимиты задаются в конфигурации.
18.4. Метрики Run
Метрика	Назначение
cards_discovered	Найденные Card
cards_processed	Обработанные Card
cards_failed	Ошибки Card
variants_collected	Полученные Variant
product_groups_created	ProductGroup
reviews_received	Полученные записи
reviews_inserted	Новые Review
reviews_updated	Новые ревизии
reviews_skipped	Пропущенные записи
reviews_unassigned	Неатрибутированные Review
source_requests	Сетевые запросы
source_retries	Повторные запросы
cache_hits	Попадания в кэш
cache_misses	Промахи кэша
embedding_hits	Найденные Embedding
embedding_misses	Новые Embedding
analysis_cache_hits	Повторно использованные результаты
duration_ms	Длительность Run

Счётчик source_requests учитывает как HTTP-запросы адаптера, так и сетевую активность браузерного сбора, если он используется.

Проверка полного cache hit требует отсутствия обеих форм сетевого обращения к маркетплейсу.
18.5. Диагностические команды
Команда	Назначение
python -m reviewlens doctor	Проверка окружения
python -m reviewlens db smoke	Проверка БД
python -m reviewlens source check --marketplace wb	Диагностика WB
python -m reviewlens source check --marketplace ozon	Диагностика Ozon
python -m reviewlens model check	Проверка ML-модели
python -m reviewlens cache inspect	Состояние кэша
python -m reviewlens history list	История Run

Обычный doctor не инициирует сетевые запросы к маркетплейсам.
18.6. Диагностические данные источника
При изменении схемы ответа разрешается сохранение минимального обезличенного диагностического фрагмента в var/diagnostics/.

Сохранение полных ответов источника отключено по умолчанию.

Диагностические файлы имеют ограничение размера и срока хранения. Они не являются рабочим хранилищем Review.
19. Безопасность и локальное окружение
19.1. Секреты
В .env хранятся пароль PostgreSQL, разрешённые API credentials и локальный секрет псевдонимизации авторских идентификаторов при использовании авторского анализа.

В .env.example находятся только названия переменных и безопасные placeholders.

Секреты запрещено:
- Коммитить в Git.
- Включать в конфигурационные хэши.
- Выводить в CLI и UI.
- Записывать в логи.
- Добавлять в отчёты.
- Передавать между маркетплейсами.
Приватность GitHub-репозитория не заменяет защиту секретов.
19.2. .gitignore
Обязательные исключения:
.env
.env.*
!.env.example

.venv/
var/
__pycache__/
*.pyc

.pytest_cache/
.mypy_cache/
.ruff_cache/

.coverage
htmlcov/

config/**/*.yaml
!config/**/*.yaml.example

compose.yaml
alembic.ini

.vscode/settings.json
.vscode/launch.json

*.dump
*.sql.gz
*.log


Правила исключений проверяются перед первым коммитом.

Шаблоны *.example не должны попадать под итоговое исключение.
19.3. Безопасность PostgreSQL
PostgreSQL доступна только локально, через привязку опубликованного порта к loopback-интерфейсу Windows.

Используются:
- Отдельная роль приложения.
- Отдельная роль миграций.
- Отдельные тестовые credentials.
- Именованный Docker volume.
- Параметризованные SQL-запросы.
- Ограниченный connection pool.
Основной пользователь приложения не должен обладать правами суперпользователя PostgreSQL.

Удаление Docker-контейнера не должно удалять именованный volume.

Команды с удалением volume не входят в обычный workflow запуска.
19.4. Валидация URL
Пользовательская ссылка принимается только после проверки:
- Разрешённой схемы HTTPS.
- Доверенного домена.
- Отсутствия credentials внутри URL.
- Допустимого формата пути.
- Отсутствия перехода на локальные и частные сетевые адреса.
- Корректности конечного URL после redirect.
Все разрешённые домены и правила путей хранятся в конфигурации маркетплейса.

Произвольные URL не передаются напрямую в HTTPX или Playwright.
19.5. Работа с внешними данными
Ответы маркетплейсов считаются недоверенными данными.

Приложение не выполняет код, полученный в ответах источника.

HTML Review экранируется перед отображением. В HTML-отчётах запрещено вставлять пользовательский текст без escaping.

При CSV-экспорте предотвращается formula injection.

TLS verification включена.
19.6. Персональные данные
Приложение не собирает контактные данные авторов и не формирует персональные профили.

При наличии пригодного author_id сохраняется псевдонимизированный author_key, сформированный через HMAC с локальным секретом и namespace маркетплейса.

Отображаемые имена авторов не нужны для основной аналитической функциональности.

Тексты Review могут содержать персональные сведения, поэтому сырые данные не публикуются в портфолио.

HMAC-псевдонимизация идентификатора не делает весь набор данных полностью анонимным.
19.7. Условия использования источников
Перед включением live-адаптера проверяются разрешённый способ доступа, условия использования источника, применимые ограничения частоты запросов и допустимость хранения получаемых данных.

Публичная доступность страницы не является автоматическим разрешением на неограниченный автоматизированный сбор.

При отсутствии допустимого доступа соответствующий live-адаптер остаётся отключённым.
19.8. Резервное копирование
Рабочие данные хранятся в PostgreSQL.

Резервные копии создаются средствами pg_dump и восстанавливаются через pg_restore.

Дампы размещаются в var/backups/.

Резервные копии не используются как альтернативная рабочая БД и не добавляются в Git.
19.9. Подготовка окружения Windows
Необходимые компоненты: Python 3.12, Git, VS Code, uv, Docker Desktop с рабочим Docker Compose.

Порядок первоначальной настройки:
1. Клонировать приватный репозиторий.
2. Выполнить uv sync.
3. Создать локальные конфигурации из *.example.
4. Заполнить .env.
5. Активировать .venv.
6. Выполнить docker compose up -d postgres.
7. Выполнить alembic upgrade head.
8. Запустить python -m reviewlens doctor.
9. Запустить python -m reviewlens db smoke.
Команда активации окружения PowerShell:

.\.venv\Scripts\Activate.ps1

Для семантического анализа устанавливается группа semantic, для desktop-интерфейса — группа ui.

Playwright browser устанавливается только при необходимости соответствующего разрешённого режима источника.
20. Отчёты, нефункциональные требования и критерии готовности
20.1. Форматы экспорта
Формат	Назначение
HTML	Читаемый аналитический отчёт
CSV	Табличный анализ
JSON	Полное структурированное представление результатов

HTML является основным пользовательским форматом отчёта.

Отчёт работает локально, без загрузки внешних JavaScript-библиотек и без сетевых запросов.
20.2. Структура HTML-отчёта
1. Параметры Job и Run.
2. Использованные маркетплейсы.
3. Дата получения данных.
4. Версия алгоритма и профиль.
5. Список обработанных Card.
6. Card Score и способ его агрегации.
7. ProductGroup и состав Variant.
8. Достаточность данных и покрытие.
9. Основные Evidence.
10. Временные графики.
11. Распределение рейтингов.
12. Cluster похожих Review.
13. Неатрибутированные Review.
14. Ошибки и ограничения анализа.
15. Предупреждение об эвристической природе Score.
20.3. Состав CSV-экспорта
var/reports/<run_id>/
├── cards.csv
├── product_groups.csv
├── reviews.csv
├── clusters.csv
├── cluster_members.csv
├── features.csv
├── report.html
└── report.json


Конкретный набор файлов зависит от выбранного формата экспорта.

CSV использует UTF-8 с BOM для совместимости с распространёнными Windows-приложениями.

Полные тексты Review включаются в экспорт только при явно выбранной соответствующей настройке.
20.4. Воспроизводимость отчётов
Отчёт строится из сохранённых AnalysisResult и Snapshot, а не из текущего состояния Review.

Обязательные метаданные:
Поле	Назначение
run_id	Run
job_id	Job
snapshot_id	Snapshot
snapshot_hash	Идентичность данных
app_version	Версия приложения
algorithm_version	Версия анализа
normalization_version	Версия нормализации
grouping_version	Версия группировки
analysis_config_hash	Настройки
model_key	Модель
data_fetched_at	Актуальность данных
generated_at	Дата формирования отчёта

20.5. Нефункциональные требования
Принятое допущение: целевое окружение для разработки и проверки производительности — обычный Windows-компьютер с SSD, 4 или более логическими CPU и 16 GB RAM, без обязательного GPU.
Требование	Целевой показатель
Запуск UI	До 5 секунд без загрузки ML-модели
Реакция UI на действие	До 200 мс
Повторный cache hit	0 запросов к маркетплейсам
Чтение кэшированного результата одной Card	До 2 секунд
Статистический анализ 1000 Review	До 5 секунд
Near-duplicates для 1000 Review	До 15 секунд
Семантический анализ 1000 Review	До 180 секунд на целевом CPU
Экспорт 1000 Review	До 10 секунд
Прогресс	Обновление не реже безопасных границ этапов
Сохранность	Сохранённые транзакции переживают аварийное завершение

Показатели являются инженерными целями приёмки, а не измеренными benchmark. Они проверяются на фактическом компьютере разработчика.

Время live-сбора не имеет жёсткой гарантии из-за зависимости от внешних источников и разрешённых лимитов запросов.
20.6. Ограничение вычислительной сложности
- Near-duplicates использует индексирование кандидатов вместо полного попарного сравнения по умолчанию.
- Semantic clustering ограничивается max_semantic_reviews.
- Попарная матрица сходства требует памяти порядка \(O(n^2)\).
- Embedding вычисляются батчами.
- ORM-выборки не загружают всю БД в память.
- UI отображает Review постранично.
- HTTP-клиенты используют connection pooling.
- Отчёты формируются по выбранному Run.
20.7. CLI-контракт готового приложения
Команда	Назначение
python -m reviewlens doctor	Проверка окружения
python -m reviewlens db smoke	Проверка PostgreSQL
python -m reviewlens source check --marketplace wb	Проверка адаптера
python -m reviewlens collect --help	Параметры сбора
python -m reviewlens analyze --help	Параметры анализа
python -m reviewlens run --help	Полный пайплайн
python -m reviewlens run --demo --marketplace both	Демонстрационный Run
python -m reviewlens model prepare	Подготовка модели
python -m reviewlens model check	Диагностика модели
python -m reviewlens cache inspect	Диагностика кэша
python -m reviewlens history list	История
python -m reviewlens export --latest --format html	Экспорт
python -m reviewlens ui	Desktop UI

Пример целевой команды live-режима:

python -m reviewlens run --marketplace both --query "пылесос" --cards 10 --reviews 200 --min-reviews 30 --review-sort newest --profile standard --cache-mode auto

Пример целевой команды автономного анализа:

python -m reviewlens run --marketplace wb --query "пылесос" --cache-mode offline

Offline mode возвращает результат только при наличии соответствующего кэша поиска и необходимых сохранённых данных.
20.8. Коды завершения CLI
Код	Значение
0	Успешное завершение
1	Необработанная техническая ошибка
2	Ошибка конфигурации или аргументов
3	PostgreSQL недоступна
4	Источник недоступен
5	Частичное завершение
6	Требуемая ML-модель недоступна
130	Отмена выполнения

Недостаточное количество Review при корректном завершении сбора возвращает код 0 и соответствующий аналитический статус.
20.9. Definition of Done для отдельного модуля
Модуль считается завершённым, если:
- Реализован публичный контракт.
- Добавлена типизация.
- Отсутствуют запрещённые зависимости.
- Все изменяемые параметры вынесены в конфигурацию.
- Обработаны ожидаемые ошибки.
- Реализовано логирование.
- Добавлены unit и необходимые integration tests.
- Проверена работа через соответствующую CLI-команду.
- Отсутствуют секреты и реальные пользовательские данные в Git.
20.10. Definition of Done для проекта
Проект считается функционально завершённым при выполнении следующих условий:
ID	Критерий приёмки
AC-01	Чистая установка проекта на Windows воспроизводима
AC-02	PostgreSQL запускается через Docker Compose
AC-03	Все миграции успешно применяются
AC-04	WB и Ozon соответствуют общему контракту
AC-05	Поиск, ссылка на товар и категория поддерживаются при наличии разрешённого источника
AC-06	Соблюдаются лимиты Card и Review
AC-07	Размеры и цвета одной модели объединяются
AC-08	Разные модели разделяются
AC-09	Общий пул Review не дублируется
AC-10	Повторный Run с актуальным кэшем не обращается к маркетплейсам
AC-11	Истёкший кэш обновляется инкрементально
AC-12	Уровни анализа работают независимо
AC-13	Embedding переиспользуются
AC-14	Каждый Score имеет Evidence
AC-15	Недостаточные данные не приводят к фиктивному Score
AC-16	Ошибка одного маркетплейса не блокирует результаты другого
AC-17	UI остаётся отзывчивым
AC-18	Отмена не повреждает данные
AC-19	Исторические результаты воспроизводимы
AC-20	HTML, CSV и JSON формируются без сетевого сбора
AC-21	Обязательные автоматические тесты проходят
AC-22	Секреты и локальные данные отсутствуют в Git
AC-23	Live-доступ к обоим маркетплейсам проверен разрешённым способом

Если AC-23 не выполнен, проект является работоспособным демонстрационным приложением с синтетическими источниками, но live-интеграция не считается завершённой.
21. Что явно вне scope
Компонент	Статус
Инсталлер Windows (.exe, .msi)	Не реализуется
Мобильное приложение	Не реализуется
Web-интерфейс	Не реализуется
Backend HTTP-сервер	Не реализуется
REST API приложения	Не реализуется
GraphQL	Не реализуется
Публичные API приложения	Не реализуются
Многопользовательский режим	Не реализуется
Регистрация пользователей	Не реализуется
Авторизация пользователей	Не реализуется
JWT, OAuth приложения	Не реализуются
Облачное развёртывание	Не реализуется
Kubernetes	Не используется
Микросервисная архитектура	Не используется
Redis	Не используется
Celery, RabbitMQ, Kafka	Не используются
SQLite, MongoDB	Не используются
Файловое хранилище вместо PostgreSQL	Не используется
Отдельная векторная БД	Не используется
Распределённый сбор	Не реализуется
Автоматический сбор по расписанию	Не реализуется
Фоновый мониторинг маркетплейсов	Не реализуется
Обход CAPTCHA и антибот-защиты	Не реализуется
Обход ограничений доступа	Не реализуется
Автоматическое сопоставление товаров WB и Ozon	Не реализуется
Анализ содержимого изображений и видео	Не реализуется
Распознавание лиц	Не реализуется
Персональное профилирование авторов	Не реализуется
Обучение собственной ML-модели	Не реализуется
Fine-tuning sentence-transformers	Не реализуется
Использование внешних LLM для скоринга	Не реализуется
Автоматическое обвинение продавцов	Не реализуется
Автоматические жалобы на Review	Не реализуются
Определение факта накрутки	Не является задачей проекта


Итоговый чек-лист разработки
Общий прогресс разработки0 из 58

0%




Этап 1. Каркас

0/5
[ ] Создан приватный GitHub-репозиторий
[ ] Настроены .gitignore и *.example
[ ] Создано окружение Python и зафиксированы зависимости
[ ] Реализованы Domain, Config и CLI
[ ] Проходит doctor

Этап 2. PostgreSQL

0/6
[ ] Настроен Docker Compose
[ ] Подключён PostgreSQL
[ ] Установлен pgvector
[ ] Реализованы ORM и репозитории
[ ] Настроены Alembic migrations
[ ] Проверены upsert и rollback

Этап 3. Wildberries

0/7
[ ] Реализован MarketplaceAdapter
[ ] Реализован WB Adapter
[ ] Подтверждён допустимый live-источник WB
[ ] Реализованы поиск и пагинация
[ ] Сохраняются Card, Variant и Review
[ ] Реализована группировка ProductGroup
[ ] Работает инкрементальный сбор

Этап 4. Статистический анализ

0/6
[ ] Реализованы Snapshot
[ ] Реализованы Statistics и Temporal
[ ] Реализованы SimHash и MinHash
[ ] Реализованы Score и Confidence
[ ] Формируются Evidence
[ ] Проверены недостаточные выборки

Этап 5. Ozon

0/5
[ ] Реализован Ozon Adapter
[ ] Подтверждён допустимый live-источник Ozon
[ ] Определяются связанные SKU
[ ] Исключено дублирование общего пула Review
[ ] Проходят контрактные тесты

Этап 6. Оркестрация

0/7
[ ] Реализованы Job и Run
[ ] WB и Ozon выполняются параллельно
[ ] Работают все режимы кэша
[ ] Повторный Run не обращается к сети
[ ] Реализованы частичные результаты
[ ] Реализована отмена
[ ] Проверено восстановление после аварии

Этап 7. Семантика

0/6
[ ] Зафиксирована ревизия ML-модели
[ ] Настроен CPU inference
[ ] Реализован Embedding cache
[ ] Реализован cosine similarity
[ ] Реализованы semantic clusters
[ ] Проверено переиспользование Embedding

Этап 8. Desktop UI

0/8
[ ] Реализована форма Job
[ ] Отображается прогресс Run
[ ] Реализована таблица Card
[ ] Отображаются Variant и ProductGroup
[ ] Доступны Score и Evidence
[ ] Отображаются Cluster и временные графики
[ ] Работают история и отмена
[ ] UI не блокируется

Этап 9. Отчёты

0/8
[ ] Реализован HTML-экспорт
[ ] Реализованы CSV и JSON
[ ] Отчёты содержат версии алгоритмов
[ ] Пройдены regression tests
[ ] Пройдены E2E tests
[ ] Проверены Ruff и mypy
[ ] Проверен .gitignore
[ ] Создан Git tag v1.0.0

 Скопировать чек-лист в Markdown