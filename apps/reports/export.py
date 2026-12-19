"""Writes a report as CSV or an Excel file."""

import csv
import io
from datetime import datetime

from django.http import HttpResponse
from django.utils import timezone

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
RISKY = ("=", "+", "-", "@", "\t", "\r")


def safe(value):
    """A cell a spreadsheet will never run as a formula."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return f"{timezone.localtime(value):%Y-%m-%d %H:%M}"
    if isinstance(value, str) and value.lstrip().startswith(RISKY):
        return f"'{value}"
    return value


def _sections(report):
    if report.figures:
        yield "Summary", ["Measure", "Value"], report.figures
    for table in report.tables:
        yield table.title, table.columns, table.rows


def as_csv(report):
    out = io.StringIO()
    # Excel needs this mark to read Hindi and other non-English text correctly.
    out.write("\ufeff")
    writer = csv.writer(out)
    several = len(list(_sections(report))) > 1
    for title, columns, rows in _sections(report):
        if several:
            writer.writerow([title])
        writer.writerow(columns)
        writer.writerows([safe(value) for value in row] for row in rows)
        if several:
            writer.writerow([])
    return out.getvalue().encode(), "text/csv; charset=utf-8"


def as_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font

    book = Workbook(write_only=True)
    for title, columns, rows in _sections(report):
        sheet = book.create_sheet(title[:31])
        for number in range(len(columns)):
            sheet.column_dimensions[chr(ord("A") + number)].width = 24
        head = []
        for name in columns:
            cell = WriteOnlyCell(sheet, value=name)
            cell.font = Font(bold=True)
            head.append(cell)
        sheet.append(head)
        for row in rows:
            values = [safe(value) for value in row]
            sheet.append(
                [ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in values]
            )
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), XLSX


FORMATS = {"csv": as_csv, "xlsx": as_xlsx}


def response(report, name, extension):
    content, content_type = FORMATS[extension](report)
    found = HttpResponse(content, content_type=content_type)
    found["Content-Disposition"] = (
        f'attachment; filename="{name}-{timezone.localdate():%Y-%m-%d}.{extension}"'
    )
    return found
