"""Regenerates NOX Co.,LTD. purchase orders.

The template is a one-page "ORDER SHEET": a label/value block (reference,
shipment, payment, end user, quote no, the two notification emails) whose
values carry a drawn underline, a bill-to block, a boxed items table with 8
fixed rows, the total, the freight forwarder lines and a footer. Each value
is covered with a white box that stays clear of the surrounding rules, and the
new text is redrawn. The items table is redrawn row by row.

Behaviors worth knowing:
  - The table has 8 printed rows. A PO with more lines is split across several
    sheets: each sheet is a copy of the template with the header and footer
    filled in and the next 8 lines in the table. The page label reads "1/3",
    "2/3", and so on, and the TOTAL is printed on the last sheet only, covering
    every line. A PO with 8 lines or fewer stays a single sheet.
  - A row's description shrinks to fit its cell, as the sample's own long
    descriptions do (items 5 and 6 print at 3.6-4.1pt).
  - Amounts print the way the sample does ("$20,306.52"): the line amount is
    quantity x unit price, and the TOTAL is recomputed from the rows.
  - Fields missing from the request keep the value that is already on the
    template.
  - Text is drawn in Helvetica, not the template's embedded CID font, which
    can't be reused for new characters.
"""

import io
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import NameObject
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

import config
from pdf_engine.common import clip_text, column_boxes, fit_size, order_columns
from pdf_engine.extractor import find_template_path
from pdf_engine.generator import _fresh_page, _render_overlay
from pdf_engine.paginate import _to_decimal

SLUG = "NOX Co.,LTD."

FONT = "Helvetica"
FONT_BOLD = "Helvetica-Bold"
FONT_ITALIC = "Helvetica-Oblique"
# pdfplumber's `top` is the top of a box whose bottom sits one descent
# (0.207 em for Helvetica) below the baseline.
BASELINE_FACTOR = 0.793
MIN_FONT_SIZE = 3.0

WHITE = (1.0, 1.0, 1.0)
BLACK = (0.0, 0.0, 0.0)
# The ORDER SHEET band is light gray (sampled at 219/255), so anything drawn over
# it is covered in that gray rather than white.
BAND_GRAY = (219 / 255,) * 3
UNDERLINE_WIDTH = 0.6

# --- Single-line text fields -------------------------------------------------
# key -> (text x, text top, cover left, cover top, cover right, cover bottom, size, align)
# Covers stop short of the surrounding rules and of neighboring text.
_TEXT_FIELDS = {
    # Header block, top right.
    "po_number": (505.9, 13.1, 503.0, 12.6, 578.0, 23.4, 10.0, "left"),
    # Footer.
    "end_user_po": (95.6, 576.4, 92.0, 575.8, 300.0, 587.6, 10.0, "left"),
    # Freight forwarder block.
    "forwarder": (16.9, 480.6, 14.0, 480.0, 300.0, 486.4, 6.0, "left"),
    "forwarder_contact": (25.9, 486.6, 14.0, 486.5, 300.0, 493.0, 6.0, "left"),
    # Signature block.
    "signatory": (493.4, 626.0, 490.0, 625.5, 580.0, 632.5, 6.0, "left"),
    "signatory_title": (493.7, 637.7, 490.0, 637.2, 580.0, 644.2, 6.0, "left"),
}

# Bill To & Ship To block (company is larger text, the rest is 6pt).
_BILL_TO_X = 99.1
_BILL_TO_COVER = (97.0, 249.0, 300.0, 290.0)  # left, top, right, bottom
_BILL_TO_COMPANY_TOP = 250.2
_BILL_TO_ADDRESS_TOPS = (261.8, 268.2)
_BILL_TO_TEL_FAX_TOP = 274.4
_BILL_TO_MAIL_TOP = 280.6

# --- Label / value block, whose values carry a drawn underline -------------
# key -> (value top, row top for the cover, row bottom for the cover, underline y top)
_UNDERLINED_X = 99.1
_UNDERLINED_RIGHT = 195.0  # the widest underline in the template ends at 190.0
_UNDERLINED_FIELDS = {
    "reference": (137.7, 137.0, 145.0, 145.0),
    "shipment": (146.2, 145.8, 153.4, 153.5),
    "payment_terms": (172.9, 172.2, 180.0, 180.2),
    "end_user": (182.1, 181.5, 189.2, 189.4),
    "quote_number": (199.2, 198.6, 206.2, 206.5),
    # The two email values sit directly under their "Please Send ..." labels,
    # which run right to x=170 -- past the cover's left edge -- so each cover
    # starts below its label's text (bottom at 215.1 / 231.9), not above it.
    "order_ack_email": (216.0, 215.5, 222.9, 223.3),
    "shipping_notice_email": (231.6, 232.0, 238.5, 238.9),
}
_UNDERLINE_TEXT_SIZE = 7.9

# --- Footer terms sentence, "■Nox accepts all additional terms mentioned on Q-801256 dated 12/01/2025".
# Everything up to "on" stays; the quote and the date after it are replaced, so they are covered
# from where the quote starts and drawn again after "on". The label's own font is a CID font that
# can't take new characters, so the replacement is Helvetica at the sentence's size.
_TERMS_QUOTE_X = 252.9   # where the old quote starts (just after "on", which ends at 247.9)
_TERMS_TOP = 596.3
_TERMS_COVER = (251.0, 595.7, 400.0, 607.6)  # left, top, right, bottom: the old quote and date only
_TERMS_SIZE = 10.0
_TERMS_RIGHT = 400.0  # nothing else prints on this line to the right of the date
# The whole sentence, for when the additional_terms_note switch is off: "■Nox" starts at x=17.3, the
# date ends at 375.6, and the full stop that closes it prints on the line below (top 606.3).
_TERMS_SENTENCE_COVER = (15.0, 595.5, 400.0, 617.0)  # left, top, right, bottom

# --- Order date, "Order Date:Dec 03 2025" (label stays; only the date is replaced)
_ORDER_DATE = (505.5, 23.1, 503.0, 22.6, 578.0, 33.4, 10.0)  # text x, top, cover l/t/r/b, size

# --- Items table ---------------------------------------------------------------
ITEM_ROWS = 8
# Top and bottom of each row's box, read from the template's row rectangles.
ROW_EDGES = (
    (347.4, 361.0),
    (361.6, 375.1),
    (375.3, 388.9),
    (389.9, 403.4),
    (404.0, 417.6),
    (418.3, 431.9),
    (432.5, 446.0),
    (446.6, 460.2),
)
# Text top of row 0 and the pitch between rows, from the sample.
FIRST_TEXT_TOP = 351.12
TEXT_PITCH = 14.18
# Vertical column edges (left, right) and how each column aligns.
_COLS = {
    "pos": (14.3, 28.3),
    "part_number": (28.3, 172.8),
    "description": (172.8, 433.1),
    "term": (433.1, 485.5),
    "unit_price": (433.1, 485.5),
    "qty": (485.5, 522.8),
    "amount": (522.8, 580.7),
}
# The Term column sits between the Description and Unit Price columns. Its
# left rule is at x=412.3 (measured from the rendered template; it is not among
# the extracted line edges), so covers must stay right of it.
_TERM_COL = (412.3, 433.1)
_UNIT_PRICE_COL = (433.1, 485.5)
_QTY_COL = (485.5, 522.8)
_ITEM_SIZE = 7.0
_PAD = 1.6
_COVER_INSET = 0.9  # keep covers clear of the 0.5pt column rules

# --- Column order ------------------------------------------------------------------
# The table's columns in the template's order, keyed like the form's `column_order` (the form's
# unit_cost / total / terms are this table's unit_price / amount / term). The form's % disc. has
# no column here, so it is ignored; every column here has a form key, so none needs an anchor.
COLUMNS = ("pos", "part_number", "description", "term", "unit_price", "qty", "amount")
FORM_KEYS = {"sno": "pos", "part_number": "part_number", "description": "description", "term": "term",
             "terms": "term", "unit_cost": "unit_price", "qty": "qty", "total": "amount"}
UI_DEFAULT_ORDER = ("sno", "part_number", "description", "qty", "unit_cost", "pct_disc", "terms", "total")
_TABLE_EDGES = (14.3, 28.3, 172.8, 412.3, 433.1, 485.5, 522.8, 580.7)
# A column keeps this width wherever it moves, so the room each value has is unchanged.
COL_WIDTHS = {key: _TABLE_EDGES[i + 1] - _TABLE_EDGES[i] for i, key in enumerate(COLUMNS)}
HEADER_LABELS = {"pos": "No.", "part_number": "Parts No.", "description": "Description", "term": "Term",
                 "unit_price": "Unit Price", "qty": "Q'ty", "amount": "Amount"}
# The table block (header band, rows and their rules) that is covered and redrawn when the order
# differs from the template's: left, top, right, bottom. It stops above the Total / Shipping Term row.
_TABLE_BLOCK = (13.8, 339.8, 581.4, 460.9)
_HEADER_BOTTOM = 347.3
_TABLE_BOTTOM = 460.4
_RULE_WIDTH = 0.5
_HEADER_LABEL_SIZE = 6.0
_HEADER_LABEL_TOP = 340.9


class _Columns:
    """Where each column sits for one PO: `order` is the left-to-right column keys and
    `boxes[key]` the (left, right) x edges. `is_default` is true when the order is the
    template's own, in which case the template's printed table is used as it is."""

    def __init__(self, column_order: list[str] | None) -> None:
        # The form's own default order (what the page sends until the user moves a column) lists
        # Qty before Unit cost and Terms near the end, which isn't this PDF's order (Term, Unit
        # Price, Q'ty). It must still give the template's printed table, so it counts as default.
        if not column_order or list(column_order) == list(UI_DEFAULT_ORDER):
            requested: list[str] = []
        else:
            requested = [FORM_KEYS[k] for k in column_order if k in FORM_KEYS]
        self.order = order_columns(requested, COLUMNS)
        self.is_default = self.order == list(COLUMNS)
        self.boxes = column_boxes(_TABLE_EDGES[0], COL_WIDTHS, self.order)
        self.edges = [self.boxes[self.order[0]][0]] + [self.boxes[k][1] for k in self.order]


# TOTAL. Covers the "Total" label and the amount, for sheets that don't print it.
_TOTAL_TEXT_RIGHT = 576.5
_TOTAL_TOP = 460.8
_TOTAL_COVER = (521.0, 461.0, 580.0, 471.5)
_TOTAL_ROW_COVER = (460.0, 461.0, 580.0, 471.5)
# Shipping term, "Shipping Term: FCA Origin" in italic; label stays.
_SHIPPING_TERM = (92.2, 462.0, 91.0, 461.3, 300.0, 470.5, 7.9)
# Sheet number, "1/1", at the right of the ORDER SHEET band.
_PAGE_LABEL_RIGHT = 562.7
_PAGE_LABEL_TOP = 56.6
_PAGE_LABEL_SIZE = 10.0
_PAGE_LABEL_COVER = (545.0, 55.0, 564.5, 67.5)


def _fit(text: str, font: str, size: float, max_width: float) -> float:
    return fit_size(text, font, size, max_width, MIN_FONT_SIZE)


def _clip(text: str, font: str, size: float, max_width: float) -> str:
    return clip_text(text, font, size, max_width)


def _cover(
    c: canvas.Canvas,
    page_height: float,
    left: float,
    top: float,
    right: float,
    bottom: float,
    color: tuple[float, float, float] = WHITE,
) -> None:
    c.saveState()
    c.setFillColorRGB(*color)
    c.rect(left, page_height - bottom, right - left, bottom - top, fill=1, stroke=0)
    c.restoreState()


def _draw_text(
    c: canvas.Canvas,
    page_height: float,
    text: str,
    x: float,
    top: float,
    size: float,
    *,
    font: str = FONT,
    align: str = "left",
) -> None:
    if not text:
        return
    c.saveState()
    c.setFont(font, size)
    c.setFillColorRGB(*BLACK)
    baseline = page_height - top - size * BASELINE_FACTOR
    if align == "right":
        c.drawRightString(x, baseline, text)
    elif align == "center":
        c.drawCentredString(x, baseline, text)
    else:
        c.drawString(x, baseline, text)
    c.restoreState()


def _replace_text(
    c: canvas.Canvas,
    page_height: float,
    text: str,
    spec: tuple[float, float, float, float, float, float, float, str],
) -> None:
    """Covers a value and draws its replacement, shrinking the text to the
    cover's width so it never runs into a neighboring element."""
    x, top, cover_left, cover_top, cover_right, cover_bottom, size, align = spec
    _cover(c, page_height, cover_left, cover_top, cover_right, cover_bottom)
    room = cover_right - x - 1.0
    drawn_size = _fit(text, FONT, size, room)
    _draw_text(c, page_height, _clip(text, FONT, drawn_size, room), x, top, drawn_size, align=align)


def _draw_underlined(c: canvas.Canvas, page_height: float, fields: dict) -> None:
    """Reference / shipment / payment / end user / quote no / emails: each value
    sits on a drawn underline whose length matches the old value, so the old
    underline is covered and a new one is drawn under the new text."""
    for key, (top, cover_top, cover_bottom, underline_top) in _UNDERLINED_FIELDS.items():
        if key not in fields:
            continue
        text = str(fields[key] or "")
        _cover(c, page_height, _UNDERLINED_X - 1.0, cover_top, _UNDERLINED_RIGHT + 1.0, cover_bottom + 0.9)
        room = _UNDERLINED_RIGHT - _UNDERLINED_X
        size = _fit(text, FONT, _UNDERLINE_TEXT_SIZE, room)
        text = _clip(text, FONT, size, room)
        _draw_text(c, page_height, text, _UNDERLINED_X, top, size)
        if text:
            width = stringWidth(text, FONT, size)
            y = page_height - underline_top
            c.saveState()
            c.setStrokeColorRGB(*BLACK)
            c.setLineWidth(UNDERLINE_WIDTH)
            c.line(_UNDERLINED_X, y, _UNDERLINED_X + width, y)
            c.restoreState()


def _draw_bill_to(c: canvas.Canvas, page_height: float, fields: dict) -> None:
    keys = ("bill_to_company", "bill_to_address", "bill_to_tel_fax", "bill_to_mail", "bill_to_contact")
    if not any(k in fields for k in keys):
        return
    left, top, right, bottom = _BILL_TO_COVER
    _cover(c, page_height, left, top, right, bottom)
    room = right - _BILL_TO_X - 1.0

    company = str(fields.get("bill_to_company") or "")
    size = _fit(company, FONT_BOLD, 12.0, room)
    _draw_text(c, page_height, company, _BILL_TO_X, _BILL_TO_COMPANY_TOP, size, font=FONT_BOLD)

    # The address prints on up to two lines, split at the first comma-free
    # break nearest the middle, matching the sample's "street" / "postcode country".
    address = str(fields.get("bill_to_address") or "")
    first, second = _split_address(address, room)
    for line, line_top in zip((first, second), _BILL_TO_ADDRESS_TOPS):
        line_size = _fit(line, FONT, 6.0, room)
        _draw_text(c, page_height, line, _BILL_TO_X, line_top, line_size)

    tel_fax = str(fields.get("bill_to_tel_fax") or "")
    _draw_text(c, page_height, tel_fax, _BILL_TO_X, _BILL_TO_TEL_FAX_TOP, _fit(tel_fax, FONT, 6.0, room))

    mail = str(fields.get("bill_to_mail") or "")
    contact = str(fields.get("bill_to_contact") or "")
    mail_line = f"Mail: {mail}   Contact: {contact}".rstrip()
    _draw_text(c, page_height, mail_line, _BILL_TO_X, _BILL_TO_MAIL_TOP, _fit(mail_line, FONT, 6.0, room))


def _split_address(address: str, max_width: float) -> tuple[str, str]:
    """Splits an address over two printed lines, breaking at a word boundary so
    the first line is as full as fits."""
    words = address.split()
    first = ""
    for index, word in enumerate(words):
        candidate = f"{first} {word}".strip()
        if stringWidth(candidate, FONT, 6.0) > max_width:
            return first, " ".join(words[index:])
        first = candidate
    return first, ""


def _format_money(value: Decimal) -> str:
    """"$20,306.52": dollar sign, "," for thousands, "." for the decimal."""
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, _, fraction = f"{abs(quantized):.2f}".partition(".")
    sign = "-" if quantized < 0 else ""
    return f"{sign}${int(whole):,}.{fraction}"


def _line_amount(item: dict) -> Decimal:
    qty = _to_decimal(item.get("qty"))
    unit_price = _to_decimal(item.get("unit_cost"))
    return (qty * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _line(c: canvas.Canvas, page_height: float, x0: float, top0: float, x1: float, top1: float) -> None:
    c.saveState()
    c.setStrokeColorRGB(*BLACK)
    c.setLineWidth(_RULE_WIDTH)
    c.line(x0, page_height - top0, x1, page_height - top1)
    c.restoreState()


def _drop_table_annotations(page) -> None:
    """The template has a drawn /Line annotation on the Term column's left rule. Annotations are
    painted above the page's content, so the white cover can't hide it; when the table is
    redrawn in another order it would cut across the new columns. Remove the annotations that
    lie inside the table block (and any /Popup that belongs to one)."""
    annots = page.get("/Annots")
    if not annots:
        return
    left, top, right, bottom = _TABLE_BLOCK
    page_height = float(page.mediabox.height)
    keep, dropped = [], []
    for ref in annots:
        annot = ref.get_object()
        x0, y0, x1, y1 = (float(v) for v in annot.get("/Rect", (0, 0, 0, 0)))
        # /Rect is bottom-up; the block is in top-down page coordinates.
        inside = x0 >= left and x1 <= right and page_height - y1 >= top - 2.0 and page_height - y0 <= bottom + 45.0
        if annot.get("/Subtype") == "/Line" and inside:
            dropped.append(ref.idnum if hasattr(ref, "idnum") else id(annot))
        else:
            keep.append(ref)
    if not dropped:
        return
    # A popup is only meaningful for its parent; drop those whose parent was dropped.
    kept = [ref for ref in keep if not (ref.get_object().get("/Subtype") == "/Popup"
            and getattr(ref.get_object().get("/Parent"), "idnum", None) in dropped)]
    from pypdf.generic import ArrayObject

    page[NameObject("/Annots")] = ArrayObject(kept)


def _draw_items_reordered(
    c: canvas.Canvas, page_height: float, items: list[dict], first_position: int, cols: _Columns
) -> None:
    """The items table in the user's column order. The template prints the header band, the
    column rules and the row rules itself, so the whole table block is covered and redrawn:
    header labels, rules and cells all follow `cols`. Each value uses the same size, padding
    and alignment as in the template's order."""
    left, top, right, bottom = _TABLE_BLOCK
    _cover(c, page_height, left, top, right, bottom)
    x0, x1 = cols.edges[0], cols.edges[-1]
    # Header band, in the same grey as the page label's band.
    _cover(c, page_height, x0, ROW_EDGES[0][0] - 7.4, x1, _HEADER_BOTTOM, color=BAND_GRAY)
    # Horizontal rules: the table's top, under the header, between rows, and the bottom.
    ys = [ROW_EDGES[0][0] - 7.4, _HEADER_BOTTOM]
    ys += [(ROW_EDGES[i][1] + ROW_EDGES[i + 1][0]) / 2 for i in range(ITEM_ROWS - 1)]
    ys.append(_TABLE_BOTTOM)
    for y in ys:
        _line(c, page_height, x0, y, x1, y)
    # Vertical rules at every column edge, the full height of the table.
    for x in cols.edges:
        _line(c, page_height, x, ys[0], x, _TABLE_BOTTOM)
    for key in cols.order:
        col_left, col_right = cols.boxes[key]
        _draw_text(
            c, page_height, HEADER_LABELS[key], (col_left + col_right) / 2, _HEADER_LABEL_TOP, _HEADER_LABEL_SIZE,
            font=FONT_BOLD, align="center",
        )

    box = cols.boxes
    for index in range(ITEM_ROWS):
        text_top = FIRST_TEXT_TOP + TEXT_PITCH * index
        pos_left, pos_right = box["pos"]
        _draw_text(c, page_height, str(first_position + index), (pos_left + pos_right) / 2, text_top, _ITEM_SIZE, align="center")
        if index >= len(items):
            continue  # a blank row keeps its printed position number only
        item = items[index]
        qty = _to_decimal(item.get("qty"))
        unit_price = _to_decimal(item.get("unit_cost"))

        part_left, part_right = box["part_number"]
        part = str(item.get("part_number") or "")
        part_room = part_right - part_left - 2 * _PAD
        part_size = _fit(part, FONT, _ITEM_SIZE, part_room)
        _draw_text(c, page_height, _clip(part, FONT, part_size, part_room), part_left + _PAD + 0.5, text_top, part_size)

        desc_left, desc_right = box["description"]
        desc = str(item.get("description") or "")
        desc_room = desc_right - desc_left - 2 * _PAD
        desc_size = _fit(desc, FONT, _ITEM_SIZE, desc_room)
        desc_top = text_top + (_ITEM_SIZE - desc_size) * 0.45  # keep small text vertically centered
        _draw_text(c, page_height, _clip(desc, FONT, desc_size, desc_room), desc_left + _PAD + 0.9, desc_top, desc_size)

        terms = str(item.get("terms") or "").strip()
        term_left, term_right = box["term"]
        _draw_text(c, page_height, terms, (term_left + term_right) / 2, text_top - 1.4, _ITEM_SIZE, align="center")
        _draw_text(c, page_height, _format_money(unit_price), box["unit_price"][1] - 0.6, text_top, _ITEM_SIZE, align="right")
        _draw_text(c, page_height, f"{qty.normalize():f}", box["qty"][1] - 1.0, text_top, _ITEM_SIZE, align="right")
        _draw_text(c, page_height, _format_money(_line_amount(item)), box["amount"][1] - 0.8, text_top, _ITEM_SIZE, align="right")


def _draw_items(
    c: canvas.Canvas, page_height: float, items: list[dict], first_position: int, cols: _Columns | None = None
) -> None:
    """Draws one sheet's rows. `first_position` is the number printed on the
    sheet's first row, so position numbers carry on across sheets. In the template's own
    column order the template's printed table is reused; any other order redraws it."""
    if cols is not None and not cols.is_default:
        _draw_items_reordered(c, page_height, items, first_position, cols)
        return
    for index in range(ITEM_ROWS):
        row_top, row_bottom = ROW_EDGES[index]
        # Clear each cell's text, staying clear of the column rules.
        for name, (left, right) in (
            ("pos", _COLS["pos"]),
            ("part", _COLS["part_number"]),
            ("desc", _COLS["description"]),
            ("term", _TERM_COL),
            ("price", _UNIT_PRICE_COL),
            ("qty", _QTY_COL),
            ("amount", _COLS["amount"]),
        ):
            # The description cell also holds the term column's left part;
            # clamp so the term cell isn't covered twice by neighbors.
            cover_right = _TERM_COL[0] if name == "desc" else right
            _cover(
                c,
                page_height,
                left + _COVER_INSET,
                row_top + _COVER_INSET * 0.5,
                cover_right - _COVER_INSET,
                row_bottom - _COVER_INSET * 0.5,
            )
        if index >= len(items):
            # Blank rows keep their printed position number, as the form has
            # eight numbered rows even when fewer are filled.
            pos_left, pos_right = _COLS["pos"]
            _draw_text(
                c, page_height, str(first_position + index), (pos_left + pos_right) / 2, FIRST_TEXT_TOP + TEXT_PITCH * index, _ITEM_SIZE, align="center"
            )
            continue

        item = items[index]
        text_top = FIRST_TEXT_TOP + TEXT_PITCH * index
        qty = _to_decimal(item.get("qty"))
        unit_price = _to_decimal(item.get("unit_cost"))
        amount = _line_amount(item)

        # Position number, centered in its narrow column.
        pos_left, pos_right = _COLS["pos"]
        _draw_text(c, page_height, str(first_position + index), (pos_left + pos_right) / 2, text_top, _ITEM_SIZE, align="center")

        part_left, part_right = _COLS["part_number"]
        part = str(item.get("part_number") or "")
        part_room = part_right - part_left - 2 * _PAD
        part_size = _fit(part, FONT, _ITEM_SIZE, part_room)
        _draw_text(
            c, page_height, _clip(part, FONT, part_size, part_room), part_left + _PAD + 0.5, text_top, part_size
        )

        # Description: shrink to fit the cell, like the sample's own long ones.
        desc_left, _ = _COLS["description"]
        desc_right = _TERM_COL[0] - _PAD
        desc = str(item.get("description") or "")
        desc_room = desc_right - desc_left - _PAD
        desc_size = _fit(desc, FONT, _ITEM_SIZE, desc_room)
        desc_top = text_top + (_ITEM_SIZE - desc_size) * 0.45  # keep small text vertically centered
        _draw_text(
            c, page_height, _clip(desc, FONT, desc_size, desc_room), desc_left + _PAD + 0.9, desc_top, desc_size
        )

        terms = str(item.get("terms") or "").strip()
        _draw_text(c, page_height, terms, (_TERM_COL[0] + _TERM_COL[1]) / 2, text_top - 1.4, _ITEM_SIZE, align="center")

        _draw_text(c, page_height, _format_money(unit_price), _UNIT_PRICE_COL[1] - 0.6, text_top, _ITEM_SIZE, align="right")
        _draw_text(c, page_height, f"{qty.normalize():f}", _QTY_COL[1] - 1.0, text_top, _ITEM_SIZE, align="right")
        _draw_text(c, page_height, _format_money(amount), _COLS["amount"][1] - 0.8, text_top, _ITEM_SIZE, align="right")


def _draw_total(c: canvas.Canvas, page_height: float, grand_total: Decimal, show: bool) -> None:
    """Prints the TOTAL on the last sheet. Earlier sheets have the printed
    "Total" label and amount covered, so the total only appears once."""
    if not show:
        left, top, right, bottom = _TOTAL_ROW_COVER
        _cover(c, page_height, left, top, right, bottom)
        return
    left, top, right, bottom = _TOTAL_COVER
    _cover(c, page_height, left, top, right, bottom)
    _draw_text(c, page_height, _format_money(grand_total), _TOTAL_TEXT_RIGHT, _TOTAL_TOP, 10.0, align="right")


def _draw_page_label(c: canvas.Canvas, page_height: float, sheet_number: int, sheet_count: int) -> None:
    """Replaces the template's "1/1" with this sheet's "n/N". A single sheet
    keeps the template's own label untouched."""
    if sheet_count == 1:
        return
    left, top, right, bottom = _PAGE_LABEL_COVER
    _cover(c, page_height, left, top, right, bottom, color=BAND_GRAY)
    _draw_text(c, page_height, f"{sheet_number}/{sheet_count}", _PAGE_LABEL_RIGHT, _PAGE_LABEL_TOP, _PAGE_LABEL_SIZE, align="right")


def _draw_shipping_term(c: canvas.Canvas, page_height: float, fields: dict) -> None:
    if "shipping_term" not in fields:
        return
    x, top, cover_left, cover_top, cover_right, cover_bottom, size = _SHIPPING_TERM
    text = str(fields["shipping_term"] or "")
    _cover(c, page_height, cover_left, cover_top, cover_right, cover_bottom)
    room = cover_right - x - 1.0
    drawn_size = _fit(text, FONT_ITALIC, size, room)
    _draw_text(c, page_height, _clip(text, FONT_ITALIC, drawn_size, room), x, top, drawn_size, font=FONT_ITALIC)


def _draw_order_date(c: canvas.Canvas, page_height: float, fields: dict) -> None:
    if "po_date" not in fields:
        return
    x, top, cover_left, cover_top, cover_right, cover_bottom, size = _ORDER_DATE
    _cover(c, page_height, cover_left, cover_top, cover_right, cover_bottom)
    text = str(fields["po_date"] or "")
    _draw_text(c, page_height, text, x, top, _fit(text, FONT, size, cover_right - x - 1.0))


_NOTE_OFF = {"false", "no", "n", "0", "off"}
_NOTE_ON = {"true", "yes", "y", "1", "on"}
# The sentence starts at "■Nox" (x 17.3); the quote and date are drawn after "on".
_TERMS_SENTENCE_X = 17.3
_TERMS_PREFIX = "Nox accepts all additional terms mentioned on"


def _terms_note_text(fields: dict) -> str | None:
    """The additional_terms_note text: whatever the user typed, "" when they cleared it. None means
    the template's sentence stays as printed (the field isn't supplied, or still holds the old
    true / false switch value "true"); the old "false" counts as cleared."""
    if "additional_terms_note" not in fields:
        return None
    note = str(fields.get("additional_terms_note") or "").strip()
    if note.lower() in _NOTE_ON:
        return None
    if note.lower() in _NOTE_OFF:
        return ""
    # An untouched note is the sentence the swap below builds from the quote and date, so it keeps
    # going through that swap and a default run prints exactly what it always did.
    quote = str(fields.get("quote_number") or "").strip()
    date = str(fields.get("quote_date") or "").strip()
    tail = " ".join(part for part in (quote, f"dated {date}" if date else "") if part)
    if note == f"{_TERMS_PREFIX} {tail}".strip():
        return None
    return note


def _draw_terms_sentence(c: canvas.Canvas, page_height: float, fields: dict) -> None:
    """The footer's "... mentioned on <quote> dated <date>". Without an edited note it swaps in the
    form's quote number and quote date (a value the form doesn't have keeps the template's). When the
    note was edited the whole sentence (and the full stop printed under it) is covered and the
    note is drawn instead; a cleared note leaves it covered and empty."""
    note = _terms_note_text(fields)
    if note is not None:
        _cover(c, page_height, *_TERMS_SENTENCE_COVER)
        if note:
            drawn = note if note.startswith("■") else "■" + note
            room = _TERMS_RIGHT - _TERMS_SENTENCE_X - 1.0
            size = _fit(drawn, FONT, _TERMS_SIZE, room)
            _draw_text(c, page_height, _clip(drawn, FONT, size, room), _TERMS_SENTENCE_X, _TERMS_TOP, size)
        return
    if "quote_number" not in fields and "quote_date" not in fields:
        return
    quote = str(fields.get("quote_number") or "").strip()
    date = str(fields.get("quote_date") or "").strip()
    _cover(c, page_height, *_TERMS_COVER)
    text = " ".join(part for part in (quote, f"dated {date}" if date else "") if part)
    room = _TERMS_RIGHT - _TERMS_QUOTE_X - 1.0
    size = _fit(text, FONT, _TERMS_SIZE, room)
    _draw_text(c, page_height, _clip(text, FONT, size, room), _TERMS_QUOTE_X, _TERMS_TOP, size)


def _draw(
    c: canvas.Canvas,
    page_height: float,
    fields: dict,
    sheet_items: list[dict],
    first_position: int,
    sheet_number: int,
    sheet_count: int,
    grand_total: Decimal,
    cols: _Columns | None = None,
) -> None:
    for key, spec in _TEXT_FIELDS.items():
        if key in fields:
            _replace_text(c, page_height, str(fields[key] or ""), spec)
    _draw_order_date(c, page_height, fields)
    _draw_terms_sentence(c, page_height, fields)
    _draw_underlined(c, page_height, fields)
    _draw_bill_to(c, page_height, fields)
    _draw_shipping_term(c, page_height, fields)
    _draw_page_label(c, page_height, sheet_number, sheet_count)
    _draw_items(c, page_height, sheet_items, first_position, cols)
    _draw_total(c, page_height, grand_total, show=sheet_number == sheet_count)


def _sheet_count(item_count: int) -> int:
    """One sheet per ITEM_ROWS lines; an empty PO still gets its one sheet."""
    return max(1, -(-item_count // ITEM_ROWS))


def generate_nox_co_ltd_po(fields: dict, line_items: list[dict], column_order: list[str] | None = None) -> bytes:
    cols = _Columns(column_order)
    path = find_template_path(SLUG)
    if path is None:
        raise FileNotFoundError(f"No template PDF found for distributor '{SLUG}'")

    items = [i for i in line_items if i and (i.get("part_number") or i.get("description"))]
    pdf_bytes = path.read_bytes()
    sheet_count = _sheet_count(len(items))
    grand_total = sum((_line_amount(item) for item in items), Decimal("0"))

    writer = PdfWriter()
    for sheet_index in range(sheet_count):
        first = sheet_index * ITEM_ROWS
        page = _fresh_page(pdf_bytes, 0)
        if not cols.is_default:
            _drop_table_annotations(page)
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        overlay = _render_overlay(
            width,
            height,
            lambda c, sheet_index=sheet_index, first=first: _draw(
                c,
                height,
                fields,
                items[first : first + ITEM_ROWS],
                first + 1,
                sheet_index + 1,
                sheet_count,
                grand_total,
                cols,
            ),
        )
        page.merge_page(overlay.pages[0])
        writer.add_page(page)

    output = io.BytesIO()
    writer.write(output)
    pdf_output = output.getvalue()

    po_number = (fields.get("po_number") or "PO").strip().replace("/", "-").replace(" ", "_") or "PO"
    out_dir = Path(config.GENERATED_DIR) / SLUG
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{po_number}.pdf").write_bytes(pdf_output)

    return pdf_output
