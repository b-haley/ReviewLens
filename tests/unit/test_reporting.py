import csv
import json
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace
from reviewlens.orchestration.scheduler import TaskQueue
from reviewlens.reporting.builder import build_report
from reviewlens.reporting.exporter import export_report
from reviewlens.reporting.named_export import export_named_report
from reviewlens.ui.content_metrics import ContentMetrics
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
    content = ContentMetrics(60, 59, 1 / 60, None, None, None, method="absa", model_version="wb-absa-v4",
                             head_counts={"delivery": {"negative": 2, "not_mentioned": 8}})
    card = replace(result.cards[0], title="=1+1 <script>alert(1)</script>", product_sku=450923645,
                   content_metrics=content)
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
    named = export_named_report(tmp_path, completed, title="Проверка экспорта", dark=True)
    html = (named / "report.html").read_text(encoding="utf-8")
    assert 'data-theme="dark"' in html
    assert "https://www.wildberries.ru/catalog/450923645/detail.aspx" in html
    assert "Индекс оригинальности" in html and "Жалобы на доставку" in html and "2 из 10" in html
    assert "wb-absa-v4" in html and "<script>" not in html
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(named / "report.xlsx") as book:
        workbook = ElementTree.fromstring(book.read("xl/workbook.xml"))
        assert [x.attrib["name"] for x in workbook.findall(".//s:sheet", ns)] == [
            "Карточки", "Показатели", "Об отчёте",
        ]
        summary = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        assert summary.find(".//s:c[@r='A2']/s:is/s:t", ns).text == card.title
        assert summary.find(".//s:c[@r='B2']/s:is/s:t", ns).text == "450923645"
        assert summary.find(".//s:f", ns) is None
        metrics = ElementTree.fromstring(book.read("xl/worksheets/sheet2.xml"))
        delivery = next(row for row in metrics.findall(".//s:row", ns) if "Жалобы на доставку" in "".join(row.itertext()))
        cells = delivery.findall("s:c", ns)
        assert cells[5].attrib["s"] == "2"
        assert [cell.find("s:v", ns).text for cell in cells[5:8]] == ["0.2", "2", "10"]
        assert "xl/tables/table2.xml" in book.namelist()


def test_empty_result(config_root: Path, tmp_path: Path) -> None:
    settings = load_settings(config_root)
    queue = TaskQueue(1)
    task = queue.submit(AnalysisRequest(Marketplace.WB, "missing", False, 1, 60), settings)
    queue.start_next()
    task = queue.finish(task.run.id, result=DesktopResult(
        Marketplace.WB, settings.app.algorithm_version, (),
    ))
    assert build_report(task)["cards"] == []
    path = export_report(tmp_path, task)
    assert "Карточки не найдены" in (path / "report.html").read_text(encoding="utf-8")
