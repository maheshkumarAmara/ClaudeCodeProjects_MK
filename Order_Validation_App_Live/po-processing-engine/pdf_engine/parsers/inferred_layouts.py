"""Template parsers for the layouts that have no real sample PO yet (the INFERRED sets in the field-mapping sheet).

Each parse_* function reads one distributor's PO into the {fields, line_items} shape Compare PDF & JSON expects.
The labels, the row anchors and the date formats come from the layout notes in the sheet's QA mock-ups; the
column ORDER and positions are assumed, so the parsers do not depend on them:

  * a line item starts on a line that holds the item number and the SKU (anchor per layout);
  * the quantity, unit price and amount are the right-most numeric cells of the row, however the row wraps;
  * header values are read by their printed label, never by position (Mindware UAE's three side-by-side
    columns are the one exception: each column is read down its own lines).

Dates are returned as ISO (2026-10-07) so Compare cannot mix up day-first and month-first dates. Amounts are
returned as plain numbers; a header total stays as printed, as Compare expects.

Treat these as drafts: re-check each against a real PO before relying on it (the mock-ups are fake POs).
"""

import re
from datetime import datetime
from pathlib import Path

from pdf_engine.extractor import open_pdf

LINE_TOLERANCE = 2.0
INDEX_RE = re.compile(r"^\d{1,3}$")
SKU_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+$")
NUMBER_RE = re.compile(r"^-?\d[\d.,]*$")
DATE_LIKE_RE = re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$")
TOTAL_RE = re.compile(r"^\s*(?:TOTAL|Total)\b")
TERM_RE = re.compile(r"(\d+)\s*months?", re.IGNORECASE)


# ----------------------------------------------------------------------------- reading helpers


def _cluster_lines(words: list[dict]) -> list[list[dict]]:
    """Words grouped onto printed lines (a sub-point offset in `top` is tolerated), each line left to right."""
    lines: list[list[dict]] = []
    anchor = None
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if anchor is not None and w["top"] - anchor <= LINE_TOLERANCE:
            lines[-1].append(w)
        else:
            lines.append([w])
            anchor = w["top"]
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _read(path: Path) -> tuple[str, list[list[dict]]]:
    """The PDF's text (every page) and its printed lines."""
    texts: list[str] = []
    lines: list[list[dict]] = []
    with open_pdf(path) as pdf:
        for page in pdf.pages:
            texts.append(page.extract_text() or "")
            lines.extend(_cluster_lines(page.extract_words()))
    return "\n".join(texts), lines


def _line_text(line: list[dict]) -> str:
    return " ".join(w["text"] for w in line)


def _find(pattern: str, text: str, group: int = 1) -> str:
    match = re.search(pattern, text)
    return match.group(group).strip() if match else ""


def _iso(text: str, *formats: str) -> str:
    """The date as ISO, tried against each format in turn; the text as printed if none fits."""
    for fmt in formats:
        try:
            return datetime.strptime(text.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return text.strip()


def _us(text: str) -> str:
    return text.replace(",", "").strip()


def _eu(text: str) -> str:
    """'1.200' -> '1200', '120.000,00' -> '120000.00', '20,00' -> '20.00'."""
    from pdf_engine.compare import to_number

    number = to_number(text, "eu")
    return str(number) if number is not None else text.strip()


# ----------------------------------------------------------------------------- line items


def _is_number(text: str) -> bool:
    return bool(NUMBER_RE.match(text)) and not DATE_LIKE_RE.match(text)


def _blocks(lines: list[list[dict]], anchor) -> list[tuple[list[dict], int]]:
    """Each row as (its words, position of its SKU word). A row is its anchor line plus the lines under it
    (a wrapped description, a wrapped SKU) up to the next anchor line or the totals."""
    blocks: list[tuple[list[dict], int]] = []
    open_row = False
    for line in lines:
        texts = [w["text"] for w in line]
        position = anchor(texts)
        if position is not None:
            blocks.append((list(line), position))
            open_row = True
        elif open_row and not _ends_rows(texts):
            blocks[-1][0].extend(line)
        else:
            open_row = False  # the totals or notes under the table: nothing more belongs to a row
    return blocks


# First words of what is printed under the table; a wrapped description never starts with one of these.
_AFTER_TABLE = {"Total", "TOTAL", "Remarks", "Remarks:", "Comments:", "QUOTE", "delivery", "Bill", "CARRIER", "Ship",
                "Page", "EU", "End", "Refer", "TERMS", "Envío"}


def _ends_rows(texts: list[str]) -> bool:
    return texts[0] in _AFTER_TABLE


def _anchor_sku(texts: list[str]) -> int | None:
    """'<item number> <SKU> ...': the SKU is the second word."""
    if len(texts) >= 2 and INDEX_RE.match(texts[0]) and SKU_RE.match(texts[1]):
        return 1
    return None


def _anchor_hcl(texts: list[str]) -> int | None:
    """'<item number> [Modified] Product Code <SKU> ...'."""
    if texts and INDEX_RE.match(texts[0]):
        rest = texts[1:]
        offset = 1
        if rest[:1] == ["Modified"]:
            rest, offset = rest[1:], offset + 1
        if rest[:2] == ["Product", "Code"] and len(rest) > 2:
            return offset + 2
    return None


def _anchor_vstecs(texts: list[str]) -> int | None:
    """'<item number> RUB<sku>-<code>~<xx00>': the printed code always starts with RUB."""
    if len(texts) >= 2 and INDEX_RE.match(texts[0]) and texts[1].startswith("RUB"):
        return 1
    return None


def _rows(lines, anchor, number_count: int = 3, plain=_us, sku_of=None, extra=None) -> list[dict]:
    """Line items. The last three numeric cells of a row are quantity, unit price and amount; a layout with more
    numeric columns (`number_count`) says so and reads them with `extra(numbers)`."""
    items = []
    for words, position in _blocks(lines, anchor):
        sku_word = words[position]
        skipped = {id(w) for w in words[: position + 1]}
        numbers = sorted([w for w in words if id(w) not in skipped and _is_number(w["text"])],
                         key=lambda w: w["x1"])[-number_count:]
        numbers.sort(key=lambda w: w["x0"])
        values = [w["text"] for w in numbers]
        rest = [w for w in words if id(w) not in skipped and w not in numbers]
        sku = sku_of(sku_word["text"], rest) if sku_of else sku_word["text"]
        item = {"part_number": sku, "description": " ".join(w["text"] for w in rest if "~" not in w["text"])}
        if extra:
            item.update(extra(values, plain))
        else:
            padded = [""] * (3 - len(values)) + values
            item.update({"qty": plain(padded[0]), "unit_cost": plain(padded[1]), "amount": plain(padded[2])})
        items.append(item)
    return items


def _fields(text: str, specs: dict[str, tuple]) -> dict:
    """{field: value}: each spec is (regex, transform or None); a field that is not printed is left out."""
    fields = {}
    for key, (pattern, transform) in specs.items():
        value = _find(pattern, text)
        if value:
            fields[key] = transform(value) if transform else value
    return fields


def _total(text: str) -> dict:
    total = _find(r"\n\s*Total\s+([\d.,]+)", "\n" + text)
    return {"total": total} if total else {}


# ----------------------------------------------------------------------------- Arrow ECS Canada


def parse_arrow_canada(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"P\.O\.NUMBER\s*:\s*(\d+)", None),
        "po_date": (r"ORDER DATE\s*:\s*(\S+)", lambda v: _iso(v, "%m/%d/%Y")),  # month first
        "end_user_po_number": (r"SHIPPING REF:\s*(\S+)", None),
        "quote_number": (r"Supplier Quote #\s*:\s*(\S+)", None),
        "ship_to_contact_name": (r"DELIVERY CONTACT NAME:\s*(.+)", None),
        "shipping_method": (r"F\.O\.B\s+(\S+)", None),
        "currency": (r"expressed in:\s*([A-Z]{3})", None),
    })
    # The SHIP VIA value wraps over 2-3 lines; it is one value, joined in order.
    carrier = re.search(r"SHIP VIA\s*\n(.*?)\n\s*F\.O\.B", text, re.S)
    if carrier:
        fields["shipping_carrier"] = " ".join(carrier.group(1).split())
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


# ----------------------------------------------------------------------------- ECS Indonesia


def parse_ecs_indonesia(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"PO[SH]\s*(\d{9})", None),
        # The date is followed by the page count ('1 of 2'), which is not part of it.
        "po_date": (r"\bDATE\s+(\d{1,2}/\d{1,2}/\d{4}|\d{1,2}-[A-Za-z]{3}-\d{4})", lambda v: _iso(v, "%m/%d/%Y", "%d-%b-%Y")),
        "quote_number": (r"Refer to Quote Rubrik\s*:\s*([A-Za-z0-9\-]+)", None),
        "end_user_po_number": (r"End user PO No\s*:\s*(.+)", None),
        "payment_terms": (r"TERMS\s*:\s*(.+)", None),
        "account_name": (r"End customer\s*:\s*(.+)", None),
    })
    fields.update(_total(text))
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


# ----------------------------------------------------------------------------- Exclusive Networks


def parse_exclusive_networks_singapore(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"(POSG\d+)", None),
        "po_date": (r"POSG\d+\s+(\d{1,2}/\d{1,2}/\d{4})", lambda v: _iso(v, "%d/%m/%Y")),
    })
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


def parse_exclusive_networks_turkey(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"Order Number\s*:\s*(\S+)", None),
        "po_date": (r"Order Date\s*:\s*(\S+)", lambda v: _iso(v, "%d/%m/%Y")),
    })
    # 'Without Pallets: FedEX International Priority with Account Number 123': carrier, service level, account.
    # The notes do not say where the carrier ends, so its first word is taken as the carrier (UPS, DHL, FedEX).
    match = re.search(r"Without Pallets:\s*(\S+)\s+(.+?)\s+with Account Number\s+(\S+)", text)
    if match:
        fields.update(shipping_carrier=match.group(1), service_level=match.group(2),
                      shipping_account_number=match.group(3))
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


def parse_exclusive_networks_uk(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"PO\s*#\s*(\S+)", None),
        "po_date": (r"(?m)^Date\s+(\d{1,2}/\d{1,2}/\d{4})", lambda v: _iso(v, "%d/%m/%Y")),
        "shipping_carrier": (r"ship via\s+(\w+)", None),
        "shipping_account_number": (r"account number is\s+([A-Za-z0-9]+)", None),
        "service_level": (r"on their\s+(.+?)\s+service", None),
    })
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


# ----------------------------------------------------------------------------- HCL (United States, Ariba)


def parse_hcl_us(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"ORDER NO\.\s*(\d{10})", None),
        "ship_to_name": (r"PLANT:\s*(.+)", None),
        "account_name": (r"End customer\s*:\s*(.+)", None),
        "shipping_method": (r"Shipping Term:\s*(.+)", None),
    })
    # 'Site Contact Details:' then '<name> <e-mail> <phone>' directly under the PLANT block.
    contact = re.search(r"Site Contact Details:\s*(.+?)\s+(\S+@\S+)\s+(\+?[\d][\d ()\-]{5,})", text)
    if contact:
        fields.update(ship_to_contact_name=contact.group(1), ship_to_email=contact.group(2),
                      ship_to_phone_number=contact.group(3).strip())
    fields.update(_total(text))
    return {"fields": fields, "line_items": _rows(lines, _anchor_hcl)}


# ----------------------------------------------------------------------------- Mindware


MINDWARE_PO = {
    "po_number": (r"PO No\s*:\s*(PO-\d+)", None),
    "po_date": (r"PO Date\s*:\s*(\d{1,2}/\d{1,2}/\d{4})", lambda v: _iso(v, "%d/%m/%Y")),
}


def parse_mindware_ksa(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, MINDWARE_PO)
    # 'Inco Terms :' only repeats the mode here ('EML'); the incoterm is 'Shipping term = <value>' under Remarks.
    fields.update(_fields(text, {"shipping_method": (r"Shipping term\s*=\s*(\S+)", None)}))
    carrier = re.search(r"(\w+)\s+A/C\s*#\s*(\S+)", text)
    if carrier:
        fields.update(shipping_carrier=carrier.group(1), shipping_account_number=carrier.group(2))
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


def _columns(lines: list[list[dict]], head: int, starts: list[float], stop: int) -> list[list[str]]:
    """The lines between `head` and `stop` split into columns that begin at the given x positions."""
    columns: list[list[str]] = [[] for _ in starts]
    for line in lines[head + 1:stop]:
        cells: dict[int, list[str]] = {}
        for w in line:
            index = max((i for i, x in enumerate(starts) if w["x0"] >= x - 2), default=0)
            cells.setdefault(index, []).append(w["text"])
        for index, words in cells.items():
            columns[index].append(" ".join(words))
    return columns


def _row_of(lines: list[list[dict]], first_words: tuple[str, ...]) -> int:
    for index, line in enumerate(lines):
        if [w["text"] for w in line][: len(first_words)] == list(first_words):
            return index
    return -1


def parse_mindware_uae(path: Path) -> dict:
    """The header prints three columns side by side (Bill To / Ship To / PO details), then Supplier / Reseller /
    End User: each column is read down its own lines."""
    text, lines = _read(path)
    fields: dict = {}
    head = _row_of(lines, ("Bill", "To"))
    supplier = _row_of(lines, ("Supplier",))
    if head >= 0 and supplier > head:
        heading = lines[head]
        starts = [heading[0]["x0"]]
        starts += [w["x0"] for w in heading if w["text"] == "Ship"][:1]
        starts += [w["x0"] for w in heading if w["text"] == "PO"][:1]
        if len(starts) == 3:
            bill, ship, details = _columns(lines, head, starts, supplier)
            po_text = "\n".join(details)
            fields.update(_fields(po_text, {
                **MINDWARE_PO,
                "quote_number": (r"Quote #\s*:\s*(\S+)", None),
                "shipping_method": (r"Inco Terms\s*:\s*(\S+)", None),  # never 'Mode of Shipment' (AIR / EML)
            }))
            forwarder = re.search(r"Forwarder\s*:\s*([^\s(]+)\s*(?:\(([^)]*)\))?", po_text)
            if forwarder:
                fields["shipping_carrier"] = forwarder.group(1)
                if forwarder.group(2):
                    fields["service_level"] = forwarder.group(2).strip()
            ship_text = "\n".join(ship)
            if ship:
                fields["ship_to_name"] = ship[0]
            fields.update(_fields(ship_text, {
                "ship_to_phone_number": (r"Ph\s*:\s*(.+)", None),
                "ship_to_contact_name": (r"Contact\s*:\s*(.+)", None),
                "ship_to_email": (r"Email\s*:\s*(\S+)", None),
            }))
        # The Reseller / End User columns end where the items table begins: its first item row.
        header = next((i for i, line in enumerate(lines) if i > supplier and _anchor_sku([w["text"] for w in line]) is not None),
                      len(lines))
        heading = lines[supplier]
        starts = [heading[0]["x0"]]
        starts += [w["x0"] for w in heading if w["text"] == "Reseller"][:1]
        starts += [w["x0"] for w in heading if w["text"] == "End"][:1]
        if len(starts) == 3 and header > supplier:
            _, reseller, end_user = _columns(lines, supplier, starts, header)
            if reseller:
                fields["partner_name"] = reseller[0]
            if end_user:
                fields["account_name"] = end_user[0]
            fields.update(_fields("\n".join(end_user), {"end_user_po_number": (r"EU LPO\s*:\s*(\S+)", None)}))
    fields.update(_total(text))
    return {"fields": fields, "line_items": _rows(lines, _anchor_sku)}


# ----------------------------------------------------------------------------- SYNNEX Metrodata Indonesia


def _synnex_columns(values: list[str], plain) -> dict:
    """Qty, Term (Mos), Unit List Price, List Total, Total Disc %, Net Amount. The unit price is the unit LIST
    price and the amount the NET amount; the list total and the discount are not compared."""
    if len(values) < 6:
        values = [""] * (6 - len(values)) + values
    qty, term, unit, _list_total, _discount, net = values
    return {"qty": plain(qty), "terms": plain(term), "unit_cost": plain(unit), "amount": plain(net)}


def parse_synnex_metrodata_indonesia(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"PO No\. / Date\s+(\d+)\s*/", None),
        "po_date": (r"PO No\. / Date\s+\d+\s*/\s*(\S+)", lambda v: _iso(v, "%d.%m.%Y")),
        "currency": (r"Currency\s+([A-Z]{3})", None),
        "payment_terms": (r"Payment Terms\s+(.+)", None),
        "quote_number": (r"Quote #\s*:\s*(.+)", None),
        "end_user_po_number": (r"User PO\s*:\s*(.+)", None),
        "total": (r"TOTAL\s+USD\s+([\d.,]+)", None),
    })
    items = _rows(lines, _anchor_sku, number_count=6, plain=_eu, extra=_synnex_columns)
    return {"fields": fields, "line_items": items}


# ----------------------------------------------------------------------------- VSTECS (Philippines, Oracle PO)


VSTECS_SKU_RE = re.compile(r"^RUB(R[A-Z0-9]*(?:-[A-Z0-9]+)+?)-[A-Z]{4}(?:-NP)?~\w{4}$")


def _vstecs_sku(printed: str, rest: list[dict]) -> str:
    """'RUBRS-BT-EDG-PE-PP-ABCD-NP~LE00' holds 'RS-BT-EDG-PE-PP'. A long code wraps ('...-ABCD-' / 'NP~ME00'),
    so the piece holding the '~' is joined on; it is the one description-free word with a tilde."""
    if "~" not in printed:
        printed += next((w["text"] for w in rest if "~" in w["text"]), "")
    match = VSTECS_SKU_RE.match(printed.replace(" ", ""))
    return match.group(1) if match else printed


def parse_vstecs_philippines(path: Path) -> dict:
    text, lines = _read(path)
    fields = _fields(text, {
        "po_number": (r"Order Number:\s*(\d+)", None),
        "quote_number": (r"QUOTE NO:\s*(\S+)", None),
        "partner_name": (r"RESELLER:\s*(.+)", None),
        "account_name": (r"END USER:\s*(.+)", None),
        "end_user_po_number": (r"END USER PO#:\s*(\S+)", None),
        "ship_to_email": (r"Ship To:.*?(\S+@[^\s,]+)", None),
        "ship_to_phone_number": (r"Contact no:\s*(.+)", None),
    })
    fields.update(_total(text))
    items = _rows(lines, _anchor_vstecs, sku_of=_vstecs_sku)
    for item in items:
        # 'Prepay, 60 Months' under the item is its term; hardware and cables have none.
        term = TERM_RE.search(item["description"])
        item["terms"] = term.group(1) if term else ""
    return {"fields": fields, "line_items": items}
