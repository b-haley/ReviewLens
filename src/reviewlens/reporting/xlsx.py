"""Local Excel tables generated from exported values, without formulas."""

import csv
import re
from itertools import chain
from math import isfinite
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from reviewlens.reporting.display import (
    collection_status,
    content_method,
    content_metrics,
    group_details,
    group_metrics,
    model_name,
    overview,
    report_status,
)

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_STYLES = f"""<styleSheet xmlns="{_NS}">
<fonts count="2">
  <font><sz val="11"/><name val="Segoe UI"/></font>
  <font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Segoe UI"/></font>
</fonts>
<fills count="3">
  <fill><patternFill patternType="none"/></fill>
  <fill><patternFill patternType="gray125"/></fill>
  <fill><patternFill patternType="solid"><fgColor rgb="FF2563EB"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4">
  <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">
    <alignment vertical="top" wrapText="1"/>
  </xf>
  <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1">
    <alignment vertical="center" wrapText="1"/>
  </xf>
  <xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
  <xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""
_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_XLSX_ESCAPE = re.compile(r"_(?=x[0-9a-fA-F]{4}_)")


def column_name(number):
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _text(value):
    value = _INVALID_XML.sub("\ufffd", str(value))
    value = _XLSX_ESCAPE.sub("_x005F_", value)
    encoded = value.encode("utf-16-le")
    if len(encoded) > 65534:
        value = encoded[:65000].decode("utf-16-le", errors="ignore") + " …"
    return escape(value)


def _cell(value, ref, style=0):
    if value is None:
        return f'<c r="{ref}" s="{style}"/>'
    if type(value) in (int, float) and isfinite(value):
        return f'<c r="{ref}" s="{style}" t="n"><v>{value}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_text(value)}</t></is></c>'


def _rels(items):
    links = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target={quoteattr(path)}/>'
                    for i, (kind, path) in enumerate(items, 1))
    return f'<Relationships xmlns="{_PKG}">{links}</Relationships>'


def _write_sheet(book, number, headers, widths, rows, *, table=False):
    last_row = 0
    with book.open(f"xl/worksheets/sheet{number}.xml", "w") as entry:
        def write(xml):
            entry.write(xml.encode("utf-8"))

        write(f'<worksheet xmlns="{_NS}" xmlns:r="{_REL}"><sheetViews><sheetView workbookViewId="0" showGridLines="0">'
              '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
              '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="19"/><cols>')
        for i, width in enumerate(widths, 1):
            write(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>')
        write("</cols><sheetData>")
        for last_row, row in enumerate(chain((headers,), rows), 1):
            if last_row > 1048576 or len(row) > 16384:
                raise ValueError("Excel worksheet limit exceeded")
            height = ' ht="36" customHeight="1"' if last_row == 1 else ''
            write(f'<row r="{last_row}"{height}>')
            for col, value in enumerate(row, 1):
                if last_row == 1:
                    style = 1
                elif isinstance(value, tuple):
                    value, style = value
                else:
                    style = 0
                write(_cell(value, f"{column_name(col)}{last_row}", style))
            write("</row>")
        write("</sheetData>")
        if table and last_row > 1:
            write('<tableParts count="1"><tablePart r:id="rId1"/></tableParts>')
        write("</worksheet>")
    if not table or last_row <= 1:
        return None
    address = f"A1:{column_name(len(headers))}{last_row}"
    columns = "".join(f'<tableColumn id="{i}" name={quoteattr(label)}/>' for i, label in enumerate(headers, 1))
    name = f"ReviewLens{number}"
    book.writestr(f"xl/worksheets/_rels/sheet{number}.xml.rels", _rels([("table", f"../tables/table{number}.xml")]))
    book.writestr(f"xl/tables/table{number}.xml",
                  f'<table xmlns="{_NS}" id="{number}" name="{name}" displayName="{name}" ref="{address}">'
                  f'<autoFilter ref="{address}"/><tableColumns count="{len(headers)}">{columns}</tableColumns>'
                  '<tableStyleInfo name="TableStyleMedium2" showRowStripes="1"/></table>')
    return f'<Override PartName="/xl/tables/table{number}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>'


def _write_book(path, sheets, *, tables=False):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as book:
        parts, refs, relations = [], [], []
        for i, (name, headers, widths, rows) in enumerate(sheets, 1):
            table = _write_sheet(book, i, headers, widths, rows, table=tables)
            if table:
                parts.append(table)
            parts.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            refs.append(f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>')
            relations.append(("worksheet", f"worksheets/sheet{i}.xml"))
        book.writestr("[Content_Types].xml",
                      f'<Types xmlns="{_CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>'
                      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                      '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                      + "".join(parts) + "</Types>")
        book.writestr("_rels/.rels", _rels([("officeDocument", "xl/workbook.xml")]))
        book.writestr("xl/_rels/workbook.xml.rels", _rels([*relations, ("styles", "styles.xml")]))
        book.writestr("xl/styles.xml", _STYLES)
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{_NS}" xmlns:r="{_REL}"><bookViews><workbookView/></bookViews>'
                      "<sheets>" + "".join(refs) + "</sheets></workbook>")


def _card_rows(report):
    for card in report["cards"]:
        originality, anomalies, reviews = overview(card)
        sku = card["product_sku"]
        details = card["product_metadata"] or {}
        yield (
            card["title"], str(sku) if sku is not None else None, reviews.value,
            (originality.value, 2), (anomalies.value, 2), collection_status(card),
            details.get("price"), card["collected_at"], content_method(card["content_metrics"]), card.get("selected_variant"),
        )


def _metric_rows(report):
    def row(card, section, model, item):
        sku = card["product_sku"]
        style = 2 if item.percent else 3 if isinstance(item.value, float) and not item.value.is_integer() else 0
        note = item.note or ("Нет данных" if item.value is None else "")
        return (card["title"], str(sku) if sku is not None else None, section, model, item.title,
                (item.value, style), item.numerator, item.denominator, note)

    for card in report["cards"]:
        for i, group in enumerate(card["result"]["groups"]):
            name = model_name(group)
            for item in chain(group_details(group), group_metrics(card, i)):
                yield row(card, "Модель товара", name, item)
        for item in content_metrics(card["content_metrics"]):
            yield row(card, "Содержание отзывов", None, item)


def write_report_xlsx(report, path):
    run, params, timing = (report[key] for key in ("run", "parameters", "timing"))
    info = (
        ("Выборка", report_status(report)), ("Примечание", report["notice"]),
        ("Предупреждение", report["warning"] or None),
        ("Начало анализа", run["started_at"]), ("Завершение анализа", run["finished_at"]),
        ("Версия скоринга", run["algorithm_version"]),
        ("Лимит отзывов", "Все отзывы" if params["all_reviews"] else params["review_limit"]),
        ("Время задачи, с", (timing["elapsed_seconds"], 3)),
        ("Получение отзывов, с", (timing["collection_seconds"], 3)),
        ("Анализ, с", (timing["analysis_seconds"], 3)),
    )
    _write_book(path, (
        ("Карточки", ("Товар", "Артикул WB", "Отзывов",
                      "Индекс оригинальности", "Выраженность аномалий", "Результат сбора", "Цена",
                      "Отзывы получены", "Метод анализа текста", "Вариант товара"),
         (38, 17, 12, 17, 18, 30, 13, 30, 32, 24), _card_rows(report)),
        ("Показатели", ("Товар", "Артикул WB", "Раздел", "Модель товара", "Показатель", "Значение",
                       "Количество", "База расчёта", "Пояснение"),
         (34, 17, 23, 24, 35, 14, 14, 15, 54), _metric_rows(report)),
        ("Об отчёте", ("Параметр", "Значение"), (30, 65), info),
    ), tables=True)


def write_xlsx(csv_path, target):
    """Keep the original single-sheet CSV converter available to callers."""
    numeric = {"attempt", "card_limit", "review_limit", "card_reviews", "variants", "unknown_reviews",
               "card_score", "source_pool", "source_total", "unattributed", "other_sku",
               "captcha_presentations", "sample_size", "score", "confidence", "coverage", "observed_weight"}
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=";")
        headers = next(reader, [])
        rows = (tuple(float(value) if name in numeric and re.fullmatch(
            r"-?\d{1,15}(?:\.\d{1,15})?(?:[eE][+-]?\d{1,3})?", value) else value
                      for name, value in zip(headers, row)) for row in reader)
        _write_book(target, (("Статистика", headers, [20] * len(headers), rows),))
