"""Builds the EDI 850 template as an Excel workbook, in the layout of the team's template:

  row 1            yellow header: Element ID | Element Name | Usage | Type | Length | Description
  per segment      one cyan row across all columns: "ISA - Interchange Control Header", Purpose, Example
  per element      one row: ID, name, usage, type, length, description

With an Analysis it adds two columns, "Value in file" and "Status", and puts the file's own segment text in the
Example line. Static values only; no formulas. Standard library plus openpyxl, no Streamlit.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import edi_analyzer as ea

YELLOW = "FFFF00"
CYAN = "75FBFD"
# status colours, only used when a file is loaded
STATUS_FILL = {"Found": "C6EFCE", "Missing": "FFC7CE", "Missing (Rubrik reads it)": "FFEB9C"}

_THIN = Side(style="thin", color="999999")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
_TOP_LEFT = Alignment(horizontal="left", vertical="top", wrap_text=True)

_BASE_WIDTHS = [14, 38, 8, 8, 9, 70]
_FILLED_WIDTHS = [30, 24]
_CHARS_PER_LINE_DESC = 85     # about what fits in the Description column


def _lines(text: str, per_line: int) -> int:
    """Rows of wrapped text needed for a string (Excel does not auto-size merged cells)."""
    if not text:
        return 1
    return max(1, sum(max(1, -(-len(part) // per_line)) for part in str(text).split("\n")))


def build_workbook(analysis: ea.Analysis | None = None, segments: list | None = None) -> Workbook:
    rows = ea.template_rows(analysis, segments)
    filled = analysis is not None and analysis.ok_to_read
    ncols = len(rows[0]["cells"])
    widths = _BASE_WIDTHS + (_FILLED_WIDTHS if filled else [])

    wb = Workbook()
    ws = wb.active
    ws.title = "EDI 850 Template"

    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w

    r = 0
    for row in rows:
        r += 1
        if row["kind"] == "header":
            for c, text in enumerate(row["cells"], start=1):
                cell = ws.cell(r, c, text)
                cell.font = Font(bold=True, size=12)
                cell.fill = PatternFill("solid", fgColor=YELLOW)
                cell.alignment = _CENTER
                cell.border = _BORDER
            ws.row_dimensions[r].height = 24
            continue

        if row["kind"] == "segment":
            lines = [f'{row["segment"]} - {row["name"]}', f'Purpose: {row["purpose"]}']
            if row["syntax_rules"]:
                lines.append("Syntax rules: " + "; ".join(row["syntax_rules"]))
            lines.append("")
            lines.append(("Example: " if not filled else "In this file: ") + row["example"])
            if row["position"]:
                lines.append(row["position"])
            text = "\n".join(lines)
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
            cell = ws.cell(r, 1, text)
            cell.alignment = _TOP_LEFT
            cell.font = Font(size=11)
            for c in range(1, ncols + 1):
                ws.cell(r, c).fill = PatternFill("solid", fgColor=CYAN)
                ws.cell(r, c).border = _BORDER
            # first line (the segment title) is bold: set the whole cell bold, then the rest regular is not possible
            # per line in one cell, so the title stays regular but the row is set apart by its fill and borders.
            total_chars = sum(widths)
            ws.row_dimensions[r].height = 15 * sum(_lines(t, max(40, total_chars - 6)) for t in lines) + 6
            continue

        values = [row["id"], row["name"], row["usage"], row["type"], row["length"], row["description"]]
        if filled:
            values += [row["value"], row["status"]]
        for c, v in enumerate(values, start=1):
            cell = ws.cell(r, c, v if v != "" else None)
            cell.border = _BORDER
            cell.alignment = _CENTER if c in (1, 3, 4, 5) else _LEFT
        if filled:
            colour = STATUS_FILL.get(row["status"])
            if colour:
                ws.cell(r, ncols).fill = PatternFill("solid", fgColor=colour)
        need = max(_lines(row["description"], _CHARS_PER_LINE_DESC), _lines(row["name"], 40),
                   _lines(row.get("value", ""), 32) if filled else 1)
        ws.row_dimensions[r].height = 15 * need + 3

    ws.freeze_panes = "A2"
    ws.sheet_view.zoomScale = 100
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return wb


def build_bytes(analysis: ea.Analysis | None = None, segments: list | None = None) -> bytes:
    buf = io.BytesIO()
    build_workbook(analysis, segments).save(buf)
    return buf.getvalue()
