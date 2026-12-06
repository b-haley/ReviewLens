"""Local named report bundles and spreadsheet export without new dependencies."""

import re
from datetime import UTC, datetime

from reviewlens.reporting.exporter import export_report
from reviewlens.reporting.xlsx import column_name, write_xlsx

__all__ = ["column_name", "export_named_report", "report_folder_name", "write_xlsx"]


def report_folder_name(title, when):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', str(title or 'Отчёт'))
    name = re.sub(r'\s+', ' ', name).strip(' .')[:100].rstrip(' .') or 'Отчёт'
    # Windows also rejects reserved device names, even with an extension.
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', name, re.IGNORECASE):
        name = '_' + name
    return f'{name} - {when:%Y-%m-%d} - {when:%H-%M-%S}'


def export_named_report(root, task, title=None, *, dark=None):
    original = export_report(root, task, xlsx=True, dark=dark)
    if not title:
        cards = task.result.cards if task.result is not None else ()
        title = cards[0].title if cards else 'Отчёт'
    name = report_folder_name(title, datetime.now(UTC).astimezone())
    destination = original.parent / name
    index = 2
    while destination.exists():
        destination = original.parent / f'{name} ({index})'
        index += 1
    original.rename(destination)
    return destination
