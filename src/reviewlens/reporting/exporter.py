"""Write self-contained, private local HTML, CSV and JSON report bundles."""

import csv
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from reviewlens.orchestration.scheduler import Task
from reviewlens.reporting.builder import build_report


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def _cell(value: Any) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    text = value if isinstance(value, str) else _json(value)
    # Prevent spreadsheet formula evaluation for untrusted text fields.
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def _rows(report: dict[str, Any]):
    metadata = {**report["run"], **report["parameters"], "source": report["source"]}
    for card in report["cards"]:
        result = card["result"]
        base = {
            **metadata, "card_id": result["external_card_id"], "title": card["title"],
            "card_reviews": card["reviews"], "variants": card["variants"],
            "exhausted": card["exhausted"], "unknown_reviews": result["unknown_reviews"],
            "transport": card.get("source"), "stop_reason": card.get("stop_reason"),
            "source_pool": card.get("source_pool"), "source_total": card.get("source_total"),
            "unattributed": card.get("unattributed"), "other_sku": card.get("other_sku"),
            "collected_at": card.get("collected_at"), "captcha_presentations": card.get("captcha_presentations"),
            "partial": report.get("partial"),
            "card_score": result["score"],
        }
        for group in result["groups"] or [None]:
            yield {**base, **(group or {})}


def _write_csv(path: Path, report: dict[str, Any]) -> None:
    fields = [*report["run"], *report["parameters"], "source", "card_id", "title",
              "card_reviews", "variants", "exhausted", "unknown_reviews", "card_score",
              "transport", "stop_reason", "source_pool", "source_total", "unattributed",
              "other_sku", "collected_at", "captcha_presentations", "partial",
              "model", "sample_size", "score", "confidence", "coverage", "observed_weight",
              "reason", "families", "features"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for row in _rows(report):
            writer.writerow({key: _cell(value) for key, value in row.items()})


def _html_value(value: Any) -> str:
    if value is None:
        return "—"
    return escape(value if isinstance(value, str) else _json(value))


def _html(report: dict[str, Any]) -> str:
    metadata = {**report["run"], **report["parameters"], "source": report["source"],
                "partial": report.get("partial"), "warning": report.get("warning")}
    info = "".join(f"<dt>{escape(key)}</dt><dd>{_html_value(value)}</dd>"
                   for key, value in metadata.items())
    cards = []
    for card in report["cards"]:
        result = card["result"]
        groups = []
        for group in result["groups"]:
            features = "".join(
                f"<tr><td>{escape(name)}</td><td>{_html_value(feature['value'])}</td>"
                f"<td>{_html_value(feature['numerator'])}</td>"
                f"<td>{_html_value(feature['denominator'])}</td></tr>"
                for name, feature in group["features"].items()
            )
            groups.append(
                f"<h3>Модель: {_html_value(group['model'])}</h3>"
                f"<p>Отзывы: {group['sample_size']} · Score: {_html_value(group['score'])} · "
                f"Confidence: {_html_value(group['confidence'])} · "
                f"Coverage: {_html_value(group['coverage'])}</p>"
                f"<p>Причина отсутствия Score: {_html_value(group['reason'])}</p>"
                "<table><thead><tr><th>Признак</th><th>Значение</th><th>Числитель</th>"
                f"<th>Знаменатель</th></tr></thead><tbody>{features}</tbody></table>"
            )
        cards.append(
            f"<section><h2>{_html_value(card['title'])}</h2>"
            f"<p>ID: {_html_value(result['external_card_id'])} · Отзывы: {card['reviews']} · "
            f"Варианты: {card['variants']} · Не определены: {result['unknown_reviews']} · "
            f"Score карточки: {_html_value(result['score'])} · "
            f"Пул исчерпан: {_html_value(card['exhausted'])}</p>"
            f"<p>Транспорт: {_html_value(card.get('source'))}; причина: {_html_value(card.get('stop_reason'))}; "
            f"другие SKU: {_html_value(card.get('other_sku'))}; без SKU: {_html_value(card.get('unattributed'))}</p>"
            + ("".join(groups) or "<p>Нет определённых моделей.</p>") + "</section>"
        )
    body = "".join(cards) or "<p>Карточки не найдены.</p>"
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>ReviewLens — отчёт</title><style>'
        'body{font:16px/1.5 system-ui,sans-serif;max-width:1050px;margin:2rem auto;padding:0 1rem}'
        'section{border-top:1px solid #ccc;padding:1rem 0}table{border-collapse:collapse;width:100%}'
        'td,th{border:1px solid #ccc;padding:.4rem;text-align:left;overflow-wrap:anywhere}'
        'dt{font-weight:bold}dd{margin:0 0 .4rem;overflow-wrap:anywhere}'
        '</style></head><body><h1>ReviewLens — отчёт</h1>'
        f'<p><strong>{"СИНТЕТИЧЕСКИЕ ДАННЫЕ" if report["source"] == "synthetic" else "РЕАЛЬНЫЕ ДАННЫЕ — охват не гарантирован"}</strong></p>'
        f'<p>{escape(report["notice"])}</p><p>Confidence — достаточность данных (0–1).</p>'
        f'<details><summary>Параметры запуска</summary><dl>{info}</dl></details>{body}</body></html>'
    )


def export_report(root: Path, task: Task) -> Path:
    report = build_report(task)
    base = root.resolve() / "var" / "reports"
    if base.resolve() != base:
        raise ValueError("Report directory must not be a symlink")
    base.mkdir(parents=True, exist_ok=True)
    destination = base / f"{task.run.id}-{uuid4().hex[:12]}"
    # Publish only once all three files have been written successfully.
    with TemporaryDirectory(prefix=".report-", dir=base) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        (staging / "report.json").write_text(_json(report) + "\n", encoding="utf-8")
        (staging / "report.html").write_text(_html(report), encoding="utf-8")
        _write_csv(staging / "report.csv", report)
        staging.rename(destination)
    return destination
