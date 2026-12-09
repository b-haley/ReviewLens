# Подготовка ReviewLens-ABSA

## Анализ в приложении

При наличии локальных весов и `config/absa.json` ReviewLens использует комплект из `data/models/<model_version>`, выбранный в `config/absa.json`. Скопируйте `config/absa.json.example` в `config/absa.json`, если рабочий файл отсутствует. Для возврата к v1 укажите `"model_version": "wb-absa-v1"`. Изменение действует со следующего запуска анализа. Для восстановления v4 из существующих локальных комплектов v1, v2 и v3 выполните из корня проекта:

```powershell
.venv-ml/Scripts/python.exe -m ml.assemble_v4 data/models
```

Для live- и кэшированных выборок WB интерфейс показывает рассчитанные моделью доли, охват каждого показателя и соответствующие целые отзывы. JSON-отчёт сохраняет выбранную версию, агрегированные метки и число слишком длинных текстов. При ошибке загрузки тематические метрики остаются недоступны, а статистический анализ завершается штатно.

## Локальное окружение Windows

Корневой `setup.ps1` готовит отдельное окружение `.venv-ml` по `requirements-windows-cpu.txt` для Windows x64 и Python 3.12. Для установки или проверки ML в уже подготовленном проекте выполните:

```powershell
.\scripts\setup_ml.ps1 -ModelArchive C:\path\wb-absa-v4.zip
```

`setup_ml.ps1` проверяет Python 3.12 x64, устанавливает закреплённый CPU-вариант PyTorch и зависимости, запускает `uv pip check` и проверяет импорт runtime. Без архива или локальных весов окружение устанавливается, но ABSA недоступна. Для обязательного наличия комплекта используйте `-RequireModel` (также поддерживается корневым `setup.ps1`).

Архив содержит комплект v4, базовый энкодер с токенизатором, лицензии, паспорт модели и хеши файлов. После проверки он устанавливается в `data/models/wb-absa-v4`. Существующий комплект проверяется на CPU и сохраняется. Чтобы создать отдельный архив из имеющегося комплекта v4:

```powershell
.venv\Scripts\python.exe -m ml.absa_archive pack data/models/wb-absa-v4 artifacts/wb-absa-v4.zip
```

Команда выведет SHA-256 архива. Рекомендуемый сценарий `.\scripts\pack_absa.ps1 -CheckInference` дополнительно проверяет архив, соответствие локальным весам и создаёт файл `.sha256`. Для другого пути используйте `-OutputPath`. Существующий архив не перезаписывается. Архив рассчитан на локальное некоммерческое использование. Сведения об источниках и лицензиях приведены в [паспорте модели](../docs/MODEL_CARD.md).

### Проверка установки и передача

Передавайте ZIP и `.sha256` отдельно от Git, только при наличии соответствующих прав. Получатель может сверить SHA-256 командой `Get-FileHash -Algorithm SHA256 <путь-к-архиву>` и установить комплект через `setup.ps1 -ModelArchive` или `scripts/setup_ml.ps1 -ModelArchive`. Проверка внутренних хешей и пробный инференс не заменяют независимую оценку качества v4. CI устанавливает CPU-окружение и выполняет ML-тесты без приватных весов; успешность обновлённого CI ещё требуется подтвердить. При сбое установки сохраните `[RUN]` и вывод faulthandler.

### Базовые веса для обучения

Базовый энкодер и быстрый токенизатор берутся из [одной ревизии RuModernBERT-small](https://huggingface.co/deepvk/RuModernBERT-small/tree/cdfe49388e1f5261c69e4b1c8c41fa9e60b9ebef), лицензия Apache 2.0. В текущей установке файлы находятся в `.venv-ml/model`. Чтобы восстановить их после пересоздания окружения, выполните:

```powershell
$destination = New-Item -ItemType Directory -Force .venv-ml/model
$revision = 'cdfe49388e1f5261c69e4b1c8c41fa9e60b9ebef'
foreach ($file in 'config.json', 'model.safetensors', 'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json') {
    $target = Join-Path $destination.FullName $file
    Invoke-WebRequest "https://huggingface.co/deepvk/RuModernBERT-small/resolve/$revision/$file" -OutFile "$target.partial" -ErrorAction Stop
    Move-Item -LiteralPath "$target.partial" -Destination $target -Force -ErrorAction Stop
}
.venv-ml/Scripts/python.exe -m ml.smoke .venv-ml/model
```

SHA-256 скачанных весов: `158fd01b16ad1d8dfd9bb7c3cf5efd3ac1dd99ef52544e3d524cfbc2de29d230`. SHA-256 `tokenizer.json`: `a648622822a938fca174540ec4bf7753541cb4130aaf52b120b186d33fae6ee6`.

Smoke работает офлайн. Он проверяет прямой проход ModernBERT на CPU с SDPA и один шаг оптимизатора для временной головы на синтетических текстах. Замер использует четыре потока и короткие повторяющиеся тексты с готовой токенизацией. Для оценки времени обучения нужны реальные длины отзывов, профиль CPU/RAM и пробный прогон тренера.

## Baseline правил (сравнение)

`application/analysis_service.py` передаёт нормализованные ревизии в `analyze_content` в синтетическом сценарии. В текущей live-ветке тематический анализ выполняет ABSA, правила остаются baseline и используются для синтетической демонстрации. Результат и списки отзывов по метрикам используются в GUI. Реализация в `analysis/content_metrics.py` считает долю пустых среди всех отзывов. Доли проблем с размером и оценок качества используют все непустые отзывы, причём размер оценивается по заголовкам одежды и обуви. MiniLM расширяет правила при косинусном сходстве от 0,80 и отрыве от противоположного прототипа от 0,12. При недоступности эмбеддингов или превышении лимита применяется режим `rules`.

Для пилотного сравнения нужны случаи с отрицанием («не маломерит»), смешанной оценкой («хорошая ткань, но торчат нитки»), размером без направления («размер не подошёл»), различием доставки и упаковки («курьер опоздал, коробка целая») и пустым текстом. Сопоставимые выходы текущего baseline — оценки качества, проблема размера и отсутствие текста. Эти выходы реализованы в ABSA; независимая оценка v4 на человеческой разметке ещё нужна.

## Валидатор и пилот разметки

Из корня проекта запустите в любом из двух окружений Python 3.12. Валидатор использует стандартную библиотеку.

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.validator data/annotation/rureviews-pilot-v1/reviews.jsonl
```

Код выхода 0 означает валидный непустой файл, 1 — ошибку формата или схемы, 2 — ошибку чтения или аргументов. В пилотный пакет входят 60 текстов RuReviews, манифест, лицензия и 12 вопросов для сверки. См. [правила разметки](../docs/ANNOTATION_GUIDE.md).

## Проверка разбиения

Пример из корня проекта на синтетических фикстурах. Для этих команд нужны локальные файлы `tests/fixtures/absa/*.jsonl`; проверьте их наличие (предыдущий переносимый архив исключал JSONL). Второй вход имитирует зарезервированный внешний gold.

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.splitter tests/fixtures/absa/split_corpus.jsonl data/splits/demo-v1 --gold tests/fixtures/absa/split_holdout.jsonl --seed 42
```

Для нового запуска укажите свободный каталог. Распределение групп и контрольные суммы записываются в манифест. См. [DATASET](../docs/DATASET.md) и [EVALUATION](../docs/EVALUATION.md).

## Короткое обучение на CPU

Подготовьте разбиение из размеченной синтетической фикстуры и запустите тренер из корня проекта.

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.splitter tests/fixtures/absa/frozen_corpus.jsonl data/splits/frozen-demo --seed 42
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/frozen-demo data/runs/frozen-demo --steps 2
```

Для нового запуска задайте свободный каталог результата. По умолчанию тренер берёт энкодер из `.venv-ml/model`, использует четыре потока, batch 4 и усечение после 128 токенов. Параметры доступны через `--help`. Перед вычислениями проверяются SHA-256 файлов модели и токенизатора, а также содержимое `train.jsonl` и `validation.jsonl` по манифесту разбиения. Пустые тексты и записи без единой метки пропускаются. Векторы отзывов вычисляются один раз и удерживаются в памяти текущего процесса. Обновляются только головы, validation loss рассчитывается после последнего шага.

Каталог результата содержит `heads.safetensors` и `manifest.json`. Головы повторно загружаются в новый экземпляр и сравниваются по логитам до публикации каталога. Манифест фиксирует порядок классов, ревизию базы, SHA-256 разбиения и весов, seed, версии библиотек, loss, время и пиковый RSS процесса. Чекпоинт восстанавливает головы поверх той же базы для инференса. Состояние AdamW не сохраняется; отдельная оценка реализована в модуле compare.

```powershell
.venv-ml/Scripts/python.exe -m pytest ml/tests -q
```

## Сравнение правил и обученных голов

Контрольный запуск из корня проекта на ранее созданном синтетическом разбиении:

```powershell
.venv-ml/Scripts/python.exe -m ml.evaluation.compare data/splits/frozen-demo data/runs/frozen-demo data/evaluation/frozen-demo-validation --partition validation --fixture
```

Отчёт `report.json` содержит метрики семи голов и парные сравнения трёх сопоставимых признаков. На размеченном реальном корпусе опустите `--fixture` и укажите соответствующие split и checkpoint. Методика, знаменатели и формат заголовков описаны в [EVALUATION](../docs/EVALUATION.md).

## Частичное дообучение на пилоте RuReviews

Проверенные пользователем метки из файла сверки импортированы в отдельную версию JSONL. Манифест хранит SHA-256 файла сверки и изменения меток. Идентификаторы товаров в RuReviews отсутствуют, поэтому флаг `--rureviews-pilot` разрешает исследовательское разбиение по текстовым дубликатам для проверенных записей этого источника.

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.splitter data/annotation/rureviews-reviewed-v1/reviews.jsonl data/splits/rureviews-reviewed-v1 --rureviews-pilot
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/rureviews-reviewed-v1 data/runs/rureviews-frozen-v1 --steps 24
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/rureviews-reviewed-v1 data/runs/rureviews-partial-v1 --steps 24 --encoder-layers 2
.venv-ml/Scripts/python.exe -m ml.evaluation.compare data/splits/rureviews-reviewed-v1 data/runs/rureviews-partial-v1 data/evaluation/rureviews-partial-v1 --partition validation
```

Флаг `--encoder-layers 2` добавляет в оптимизатор два последних блока с отдельным шагом обучения `2e-5`. Чекпоинт сохраняет их в `encoder_tail.safetensors` и проверяет восстановление логитов. Команда оценки проверяет хеши хвоста и голов и загружает их поверх зафиксированной базы. Для повторного запуска используйте свободные каталоги.

## Расширение RuReviews

Команда `ml.datasets.expand_rureviews` добавляет слабые метки только в train и исключает связанные дубликаты всего проверенного пилота. Модуль проверяет SHA-256 исходного TSV. Фильтрация выполняется офлайн через `pymorphy3==2.0.6`, `pymorphy3-dicts-ru==2.4.417150.4580142` и `dawg2-python==0.9.0`. Используйте опубликованный TSV ревизии из [DATASET](../docs/DATASET.md) и приложенную к нему копию лицензии. Узкие правила и их связь с правками разметки описаны в [ANNOTATION_GUIDE](../docs/ANNOTATION_GUIDE.md).

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.expand_rureviews data/raw/rureviews.csv data/splits/rureviews-reviewed-v1 data/annotation/rureviews-reviewed-v1/LICENSE data/splits/rureviews-expanded-v1 --size 3600
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/rureviews-expanded-v1 data/runs/rureviews-expanded-heads-v1 --init-run data/runs/rureviews-frozen-v1 --steps 912 --batch-size 8
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/rureviews-expanded-v1 data/runs/rureviews-expanded-partial-v1 --init-run data/runs/rureviews-expanded-heads-v1 --steps 456 --batch-size 8 --encoder-layers 2
.venv-ml/Scripts/python.exe -m ml.training.frozen data/splits/rureviews-reviewed-v1 data/runs/rureviews-expanded-adapted-v1 --init-run data/runs/rureviews-expanded-heads-v1 --steps 48 --batch-size 8
```

`--init-run` восстанавливает веса по манифесту и контрольным суммам. Каждый этап запускает новый оптимизатор. Источник подходит для локального расширенного пилота. Условия исходной площадки и применимость результатов к WB требуют отдельной проверки.

## Локальная модель WB ABSA v1

Комплект `data/models/wb-absa-v1` содержит веса, токенизатор, манифест и измерения. Для одного отзыва передайте файл UTF-8. Для серии отзывов добавьте `--jsonl` и передайте строки JSON с полями `id` и `text`.

```powershell
.venv-ml/Scripts/python.exe -m ml.inference data/models/wb-absa-v1 data/models/wb-absa-v1/example.txt
```

Процесс выполняется офлайн на CPU. Результат содержит семь предложенных меток, оценки по классам и признак усечения. Поле `uncertain` отмечает задачи с разницей между двумя ведущими оценками меньше 0,15. Это подсказка для проверки. Оценки по классам выводятся без калибровки. Пустой отзыв возвращает `empty_text`.

Для воспроизведения подготовьте `filtered.csv` из [зафиксированной ревизии](https://huggingface.co/datasets/Hplss/wb-review-dataset/tree/c207a9df3e78b0fbf22ece02dcafdd84481165b1) и файл `LICENSE-DATA` из [репозитория автора](https://github.com/ProphetSunboy/wb-review-dataset/blob/main/LICENSE-DATA). Промежуточный каталог, полученный командой `prepare`, содержит рабочий отбор и список ID для независимой разметки. Команда `build` добавляет готовую поштучную разметку и синтетику из `data/annotation/wb-absa-v1`.

```powershell
.venv-ml/Scripts/python.exe -m ml.datasets.wb_pilot prepare data/raw/filtered.csv data/tmp/wb-prepared
.venv-ml/Scripts/python.exe -m ml.datasets.wb_pilot build data/tmp/wb-prepared data/annotation/wb-absa-v1/audit-labels.json data/annotation/wb-absa-v1/synthetic.jsonl data/raw/LICENSE-DATA data/splits/wb-absa-rebuilt
.venv-ml/Scripts/python.exe -m ml.datasets.wb_pilot adapt data/splits/wb-absa-rebuilt data/annotation/wb-absa-v1/adapt-labels.json data/splits/wb-absa-adapt-rebuilt
```

Данные WB опубликованы под CC BY-NC-SA 4.0. Комплект подготовлен для локального некоммерческого использования. Контрольные отзывы размечены с помощью LLM без независимой ручной проверки. Для подтверждения качества на рабочих данных потребуется ручная проверка большего набора.

## Целевое улучшение размера и доставки в WB ABSA v2

Сравниваются точечная разметка 73 реальных отзывов, 160 синтетических контрастных примеров из 16 семейств и их сочетание. Все варианты используют 72 прежних обучающих отзыва для сохранения ранее изученных случаев. Заморожены базовый энкодер, его дообученные блоки и пять остальных голов. Веса классов вычисляются по каждой обучающей части. Контрольные группы выделены до обучения. Отчёт по validation содержит сравнение на 25 отзывах и позволяет выбрать голову отдельно для каждого аспекта.

```powershell
.venv-ml/Scripts/python.exe -m ml.training.wb_focus data/splits/wb-focus-v2/combined data/models/wb-absa-v1 data/runs/wb-focus-combined-repeat --steps 160
.venv-ml/Scripts/python.exe -m ml.inference data/models/wb-absa-v2 data/models/wb-absa-v2/example.txt
```

Для старта одиночного или пакетного инференса версия передаётся путём к её комплекту. Те же команды поддерживают комплект v1.

## Эксперимент с двухэтапной оценкой доставки

Модуль `ml.datasets.wb_delivery` отбирает новые товарные группы из зафиксированного снимка WB и исключает связанные дубликаты прежних корпусов. Из обучающего пула `ml.training.wb_delivery select` выбирает расхождения v1 и v2, конфликты с текстовыми признаками и примеры с малым разрывом между ведущими классами. Поштучные метки и результаты отбора находятся в `data/annotation/wb-delivery-v3`.

Команда `ml.training.wb_delivery fit` обучает обычную голову и каскад на одинаковых данных. Первый этап каскада оценивает наличие доставки, второй — тональность при наличии темы. Порог выбирается на validation. На тесте отдельно записаны ошибки на отзывах только об упаковке. Веса энкодера и остальные шесть выходов совпадают с v1.

```powershell
.venv-ml/Scripts/python.exe -m ml.inference data/models/wb-absa-delivery-v3 data/models/wb-absa-delivery-v3/example.txt
```

Для каскада поле `delivery_gate` показывает оценку наличия темы и выбранный порог. Комплект предназначен для воспроизведения пилота. V1 остаётся базой сравнения; desktop по локальной конфигурации использует v4.

## Воспроизводимость и права
В публичном репозитории сохраняются исходники и синтетические тестовые примеры, но не реальные отзывы, локальные пакеты разметки, веса или отчёты с текстами. Команды, которые ссылаются на `data/`, требуют соответствующих локальных артефактов; получение одной базовой модели не восстанавливает дообученные веса. Соблюдайте условия каждого источника.

<!-- reviewlens-web-v1 -->
## Web deployment

Для Windows используется существующее `.venv-ml`. Для Linux нужен отдельный `.venv-ml/bin/python` и совместимый набор CPU-зависимостей; Windows requirements не являются проверенным Linux lock. Веса передаются отдельно. См. `docs/WEB.md` в корне проекта.


<!-- reviewlens-web-warm-runtime-v1 -->
### Web: постоянные ресурсы backend

Актуальный режим Web заменяет прежний локальный интерактивный браузер: `start_web.ps1` запускает реальный анализ, а `-Demo` — синтетическую демонстрацию без ABSA/Chromium. `-Live -HttpOnly` оставляет только HTTP и предзагружает ABSA. При старте реального режима backend дожидается локального ABSA-инференса; при включённой семантике также загружает и проверяет encoder. В режиме серверного Chromium один фоновый процесс живёт до остановки Web; для операций сбора создаются изолированные контексты/вкладки и закрываются по завершении или отмене. Клиент получает только Web/API-результаты; чужие вкладки, расширения и перенос cookies не используются. Проверка CAPTCHA/отказ доступа завершает сбор. Требования к серверной изоляции и инструкции — `docs/WEB.md`. Desktop не меняется. Локальная Windows-приёмка и реальный серверный сбор остаются неподтверждёнными.
