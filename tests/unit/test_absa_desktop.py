import asyncio
import json
from threading import Event
from types import SimpleNamespace

from reviewlens.analysis.absa import (
    AbsaRuntime,
    AbsaService,
    AbsaUnavailable,
    Prediction,
)
from reviewlens.ui.content_metrics import analyze_model_content, aspect_counts


def _review(text):
    return SimpleNamespace(text_original=text, text_normalized=text)


async def test_absa_counts_exclude_uncertain_head_and_truncated_review():
    first, second, long, blank = map(_review, ("Коробка порвана", "Доставили поздно", "Длинный отзыв", " "))

    async def predict(texts, progress):
        assert texts == [first.text_original, second.text_original, long.text_original]
        return [
            Prediction({"delivery": "negative", "packaging": "negative"}, frozenset({"delivery"}), False),
            Prediction({"delivery": "negative", "packaging": "not_mentioned"}, frozenset(), False),
            Prediction({"quality": "negative"}, frozenset(), True),
        ]

    evidence = {}
    content = await analyze_model_content(
        SimpleNamespace(version="wb-absa-v4", predict=predict), (first, second, long, blank),
        progress=lambda _: None, evidence=evidence,
    )
    assert content.no_text_ratio == 1 / 4
    assert content.truncated == 1
    assert content.quality_issue_ratio is None
    assert aspect_counts(content.head_counts, "packaging_issue_ratio") == (1, 2)
    assert aspect_counts(content.head_counts, "delivery_issue_ratio") == (1, 1)
    assert evidence[-1, "delivery_issue_ratio"] == (second,)
    assert evidence[-1, "packaging_issue_ratio"] == (first,)
    assert evidence[-1, "no_text_ratio"] == (blank,)


async def test_unavailable_model_keeps_empty_review_metric():
    async def predict(texts, progress):
        raise AbsaUnavailable("Настройка модели")

    content = await analyze_model_content(
        SimpleNamespace(version="wb-absa-v1", predict=predict), (_review(" "), _review("Отзыв")),
        progress=lambda _: None,
    )
    assert content.method == "absa_unavailable"
    assert content.model_message == "Настройка модели"
    assert content.no_text_ratio == 0.5
    assert content.head_counts is None


async def test_json_model_selection_is_captured_per_analysis(tmp_path, monkeypatch):
    config = tmp_path / "config" / "absa.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"model_version": "wb-absa-v4"}))
    current = AbsaService(tmp_path)
    config.write_text(json.dumps({"model_version": "wb-absa-v1"}))
    previous = AbsaService(tmp_path)
    calls = []

    async def predict(self, executable, bundle, texts, progress):
        calls.append((bundle.name, texts))
        return {text: Prediction({"sentiment": bundle.name}, frozenset(), False) for text in texts}

    monkeypatch.setattr(AbsaService, "_predict_pending", predict)
    current_rows = await current.predict(["Отзыв", "Отзыв"], lambda _: None)
    previous_rows = await previous.predict(["Отзыв"], lambda _: None)
    assert current_rows[0] == current_rows[1]
    assert current_rows[0] != previous_rows[0]
    assert await current.predict(["Отзыв"], lambda _: None) == current_rows[:1]
    assert calls == [("wb-absa-v4", ["Отзыв"]), ("wb-absa-v1", ["Отзыв"])]


async def test_desktop_model_preloads_reuses_and_reloads_when_json_changes(tmp_path, monkeypatch):
    config = tmp_path / "config" / "absa.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"model_version": "wb-absa-v4"}))
    warmed = Event()
    started, stopped = [], []

    async def start(executable, bundle, root):
        started.append(bundle.name)
        warmed.set()
        return SimpleNamespace(returncode=None, version=bundle.name)

    async def predict(process, texts, progress):
        return {text: Prediction({"sentiment": process.version}, frozenset(), False) for text in texts}

    async def stop(process):
        stopped.append(process.version)

    monkeypatch.setattr("reviewlens.analysis.absa._start_worker", start)
    monkeypatch.setattr("reviewlens.analysis.absa._predict_batches", predict)
    monkeypatch.setattr("reviewlens.analysis.absa._stop_worker", stop)
    runtime = AbsaRuntime(tmp_path)
    try:
        assert await asyncio.to_thread(warmed.wait, 5)
        for text in ("отзыв первый", "отзыв второй"):
            await AbsaService(tmp_path, runtime).predict([text], lambda _: None)
        assert started == ["wb-absa-v4"]
        config.write_text(json.dumps({"model_version": "wb-absa-v1"}))
        await AbsaService(tmp_path, runtime).predict(["отзыв третий"], lambda _: None)
        assert started == ["wb-absa-v4", "wb-absa-v1"]
        assert stopped == ["wb-absa-v4"]
    finally:
        runtime.close()
    assert stopped == started
