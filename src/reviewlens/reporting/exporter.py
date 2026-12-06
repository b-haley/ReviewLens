"""Write self-contained, private local HTML, CSV and JSON report bundles."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from reviewlens.orchestration.scheduler import Task
from reviewlens.reporting.builder import build_report
from reviewlens.reporting.html import render_html
from reviewlens.reporting.xlsx import write_report_xlsx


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
            "selected_variant": card.get("selected_variant"), "selected_variant_sku": card.get("selected_variant_sku"),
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
              "card_reviews", "variants", "selected_variant", "selected_variant_sku", "exhausted", "unknown_reviews", "card_score",
              "transport", "stop_reason", "source_pool", "source_total", "unattributed",
              "other_sku", "collected_at", "captcha_presentations", "partial",
              "model", "sample_size", "score", "confidence", "coverage", "observed_weight",
              "reason", "families", "features"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for row in _rows(report):
            writer.writerow({key: _cell(value) for key, value in row.items()})


def export_report(root: Path, task: Task, *, xlsx: bool = False, dark: bool | None = None) -> Path:
    report = build_report(task)
    base = root.resolve() / "var" / "reports"
    if base.resolve() != base:
        raise ValueError("Report directory must not be a symlink")
    base.mkdir(parents=True, exist_ok=True)
    destination = base / f"{task.run.id}-{uuid4().hex[:12]}"
    # Publish after every requested file has been written successfully.
    with TemporaryDirectory(prefix=".report-", dir=base) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        (staging / "report.json").write_text(_json(report) + "\n", encoding="utf-8")
        (staging / "report.html").write_text(render_html(report, dark=dark), encoding="utf-8")
        _write_csv(staging / "report.csv", report)
        if xlsx:
            write_report_xlsx(report, staging / "report.xlsx")
        staging.rename(destination)
    return destination
