import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace
from reviewlens.orchestration.scheduler import TaskQueue
from reviewlens.reporting.builder import build_report
from reviewlens.reporting.exporter import export_report
from reviewlens.ui.service import AnalysisRequest, DesktopResult, analyze_request


def test_pending_cannot_export(config_root: Path, tmp_path: Path) -> None:
    queue = TaskQueue(2)
    task = queue.submit(AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60),
                        load_settings(config_root))
    with pytest.raises(ValueError):
        export_report(tmp_path, task)
    assert not (tmp_path / "var").exists()


@pytest.mark.asyncio
async def test_report_bundle(config_root: Path, tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    settings = load_settings(config_root)
    queue = TaskQueue(2)
    request = AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60, True)
    pending = queue.submit(request, settings)
    queue.start_next()
    result = await analyze_request(root, request, settings=settings)
    card = replace(result.cards[0], title="=1+1 <script>alert(1)</script>")
    completed = queue.finish(pending.run.id, result=replace(result, cards=(card,)))
    first = export_report(tmp_path, completed)
    second = export_report(tmp_path, completed)
    assert first != second
    payload = json.loads((first / "report.json").read_text(encoding="utf-8"))
    assert payload["run"]["run_id"] == str(completed.run.id)
    assert payload["source"] == "synthetic"
    assert payload["cards"][0]["result"]["score"] == card.result.score
    assert "value" not in payload["parameters"]
    html = (first / "report.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html
    with (first / "report.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter=";"))
    assert rows and rows[0]["title"].startswith("'=1+1")
    assert json.loads(rows[0]["features"])


def test_empty_result(config_root: Path, tmp_path: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(1)
    task = queue.submit(AnalysisRequest(Marketplace.OZON, "missing", False, 1, 60), settings)
    queue.start_next()
    task = queue.finish(task.run.id, result=DesktopResult(
        Marketplace.OZON, settings.app.algorithm_version, (),
    ))
    assert build_report(task)["cards"] == []
    path = export_report(tmp_path, task)
    assert "Карточки не найдены" in (path / "report.html").read_text(encoding="utf-8")
