"""Export local attendance records as safe CSV and formatted Excel files."""

from __future__ import annotations

import csv
import uuid
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from attendance.storage import Database

HEADERS = [
    "Roll number",
    "Name",
    "Class",
    "Subject",
    "Session ID",
    "Session start",
    "Session end",
    "Status",
    "First seen",
    "Score",
    "Source",
    "Pipeline",
]


def safe_cell(value):
    """Keep student-entered strings from being interpreted as spreadsheet formulas."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def export_session(database: Database, session_id: int, directory: Path) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    rows = database.report_rows(session_id)
    stem = f"session-{session_id:04d}"
    csv_path = directory / f"{stem}.csv"
    xlsx_path = directory / f"{stem}.xlsx"
    # Atomic replacement avoids leaving a partial report if an export fails.
    export_id = uuid.uuid4().hex
    csv_temporary = directory / f".{stem}.{export_id}.csv.tmp"
    xlsx_temporary = directory / f".{stem}.{export_id}.xlsx.tmp"
    try:
        with csv_temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADERS)
            for row in rows:
                writer.writerow([safe_cell(row[column]) for column in HEADERS])
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Attendance"
        sheet.append(HEADERS)
        for row in rows:
            sheet.append([safe_cell(row[column]) for column in HEADERS])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="253A53")
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, header in enumerate(HEADERS, 1):
            width = (
                max(len(header), *(len(str(row[header])) for row in rows)) if rows else len(header)
            )
            sheet.column_dimensions[get_column_letter(index)].width = min(width + 3, 38)
        workbook.save(xlsx_temporary)
        workbook.close()
        csv_temporary.replace(csv_path)
        xlsx_temporary.replace(xlsx_path)
        return csv_path, xlsx_path
    finally:
        csv_temporary.unlink(missing_ok=True)
        xlsx_temporary.unlink(missing_ok=True)
