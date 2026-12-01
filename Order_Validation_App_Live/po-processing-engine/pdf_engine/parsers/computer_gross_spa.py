"""Template parser for Computer Gross spa purchase orders.

The sample is a single landscape page: a header block (PO number, date,
payment terms, bill-to), a four-column details block (Distributor, Reseller,
End User, Ship To), the items table, the total, and the shipping / importer-of-
record (IOR) lines. Everything is split by x-position and label row rather than
by fixed boxes, so a differently sized PO still reads correctly.

This only loads the template into the editor. There is no generator for
Computer Gross spa yet, so generate/preview are rejected until one is added.
"""

import re
from pathlib import Path

from pdf_engine.extractor import open_pdf

LINE_TOLERANCE = 2.0
SKU_RE = re.compile(r"^R[A-Z]?-[A-Z0-9]+(-[A-Z0-9]+)+$")  # a Rubrik SKU: RS-BT-FE-PE-PP, RH-7404-01

# Details block: label rows and the four value columns (x0 ranges).
DETAIL_COLUMNS = {
    "distributor": (118, 262),
    "reseller": (262, 366),
    "end_user": (366, 458),
    "ship_to": (458, 620),
}
DETAIL_ROWS = {
    "Company Name:": "company",
    "Address:": "address",
    "City:": "city",
    "Postal Code:": "postal_code",
    "Contact Person:": "contact",
    "Tel:": "phone",
    "E-mail:": "email",
}
DETAILS_TOP = (183.0, 235.0)
END_USER_PO_TOP = (256.0, 264.0)
END_USER_PO_LEFT = 118.0
VAT_TOP = (458.0, 466.0)

# Items table columns (x0 ranges), measured from the sample.
COL_PART_NUMBER = (28, 120)
COL_DESCRIPTION = (120, 290)
COL_QTY = (290, 340)
COL_TERM = (340, 365)
COL_PRICE = (490, 560)
COL_TOTAL = (560, 700)
ITEMS_TOP = (284.0, 366.0)

IOR_ROWS = {
    "IOR Name": "ior_name",
    "IOR Street Address": "ior_street",
    "IOR City": "ior_city",
    "IOR State": "ior_state",
    "IOR Zip": "ior_zip",
    "IOR Country": "ior_country",
    "IOR Contact (Name,Phone,Email)": "ior_contact",
}

HEADER_PATTERNS = {
    "po_number": r"Ordine di acquisto nr\.: (\S+)",
    "po_date": r"Date: (\S+)",
    "payment_terms": r"Pagamento: (.+)",
    "quote_number": r"Quote ID: (\S+)|^(Q-\d+)$",
    "total": r"TOTAL (\S+)",
    "quote_date": r"DATED (\S+)",
}


def _cluster_lines(words: list[dict], key: str = "top") -> list[list[dict]]:
    """Groups words onto printed lines, tolerating the 4pt/5pt font offset. `key` is the vertical edge compared:
    "top" (the default) or "bottom", the baseline, which does not move with the font size."""
    lines: list[list[dict]] = []
    anchor = None
    for w in sorted(words, key=lambda w: (w[key], w["x0"])):
        if anchor is not None and w[key] - anchor <= LINE_TOLERANCE:
            lines[-1].append(w)
        else:
            lines.append([w])
            anchor = w[key]
    return lines


def _text(words: list[dict], x_range: tuple[float, float]) -> str:
    return " ".join(
        w["text"] for w in sorted(words, key=lambda w: w["x0"]) if x_range[0] <= w["x0"] < x_range[1]
    )


def _plain_number(text: str) -> str:
    # Prices print EU-style ("$13.520,00", "1294,8", "1,23"): "." groups
    # thousands and "," is the decimal mark.
    text = text.replace("$", "").strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return text


def _parse_header(page) -> dict[str, str]:
    values = {key: "" for key in HEADER_PATTERNS}
    words = page.extract_words()
    # Lines are first grouped by `top` (as the stored sample prints), then by the baseline (`bottom`). A value that
    # prints larger than its label has a different `top` but the same baseline, so only the baseline grouping puts
    # "Ordine di acquisto nr.:" and a bigger "9000001" on one line (the Drive sample prints it that way).
    line_sets = (_cluster_lines(words), _cluster_lines(words, key="bottom"))
    for clustered in line_sets:
        lines = [" ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"])) for line in clustered]
        for line in lines:
            for key, pattern in HEADER_PATTERNS.items():
                if values[key]:
                    continue
                match = re.search(pattern, line)
                if match:
                    values[key] = next(g for g in match.groups() if g).strip()
    # "Quote ID:" prints its value far to the right on the same line, so the
    # first pattern normally matches; the bare Q-number is only a fallback.
    # The end-user PO value prints in larger text, about a point above its
    # label's baseline, so it never lands on the label's line.
    values["end_user_po"] = " ".join(
        w["text"]
        for w in sorted(page.extract_words(), key=lambda w: w["x0"])
        if END_USER_PO_TOP[0] <= w["top"] < END_USER_PO_TOP[1] and w["x0"] >= END_USER_PO_LEFT
    )
    return values


def _parse_billing(page) -> dict[str, str]:
    """Bill-to line and invoice / license emails, left of the NOTE block."""
    words = [w for w in page.extract_words() if 120 <= w["x0"] < 440 and 120 <= w["top"] < 152]
    lines = _cluster_lines(words)
    texts = [" ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"])) for line in lines]
    return {
        "bill_to": texts[0] if texts else "",
        "license_email": texts[1] if len(texts) > 1 else "",
        # The invoice emails wrap onto a second line ("... +" / "...").
        "invoice_email": " ".join(texts[2:]),
    }


def _parse_details(page) -> dict[str, str]:
    words = [w for w in page.extract_words() if DETAILS_TOP[0] <= w["top"] < DETAILS_TOP[1]]
    values: dict[str, str] = {}
    for line in _cluster_lines(words):
        label = _text(line, (0, 118))
        key = DETAIL_ROWS.get(label)
        if not key:
            continue
        for column, x_range in DETAIL_COLUMNS.items():
            values[f"{column}_{key}"] = _text(line, x_range)
    return values


def _parse_items(page) -> list[dict]:
    words = [w for w in page.extract_words() if ITEMS_TOP[0] <= w["top"] < ITEMS_TOP[1]]
    items: list[dict] = []
    for line in _cluster_lines(words):
        part_number = _text(line, COL_PART_NUMBER)
        # The table is followed by blank rows that print only "$0,00"; a real
        # row always has a part number.
        if not part_number:
            continue
        items.append(
            {
                "part_number": part_number,
                "description": _text(line, COL_DESCRIPTION),
                "qty": _plain_number(_text(line, COL_QTY)),
                "unit_cost": _plain_number(_text(line, COL_PRICE)),
                "pct_disc": "",
                "terms": _text(line, COL_TERM),
            }
        )
    return items


def _parse_shipping(page) -> dict[str, str]:
    words = [w for w in page.extract_words() if 380.0 <= w["top"] < 475.0]
    values: dict[str, str] = {}
    for line in _cluster_lines(words):
        label = _text(line, (0, 118))
        value = _text(line, (118, 700))
        if label.startswith("Shipping"):
            # The shipping method is printed in larger text, further right.
            values["shipping_method"] = _text(line, (200, 700))
        elif label in IOR_ROWS:
            values[IOR_ROWS[label]] = value
    # The VAT number prints on the "Excluding APAC & Non-EU" label row, run
    # together with it with no space ("Non-EU04801490485"), so pdfplumber
    # returns one word that starts inside the label column. Take the trailing
    # run of digits from that row instead of filtering by x-position.
    vat_row = " ".join(
        w["text"]
        for w in sorted(page.extract_words(), key=lambda w: w["x0"])
        if VAT_TOP[0] <= w["top"] < VAT_TOP[1]
    )
    vat_match = re.search(r"\d{8,}$", vat_row)
    values["vat_number"] = vat_match.group(0) if vat_match else ""
    return values


# ---- label-based reads ---------------------------------------------------------------------------------------
# The reads above use positions measured on one real PO. These find the same values by their printed label, so a PO
# laid out a little differently (a Drive sample, a re-exported PDF) still reads. They only fill what the position
# read left empty, so the stored sample keeps reading exactly as before.

_DETAIL_LABEL_KEYS = {"Company": "company", "Address": "address", "City": "city", "Postal": "postal_code",
                      "Contact": "contact", "Tel": "phone", "E-mail": "email"}


def _column_starts(words: list[dict]) -> dict[str, float] | None:
    """x of each details column heading ('Distributor', 'Reseller', 'End User', 'SHIP TO'), or None if not all are found."""
    starts: dict[str, float] = {}
    for line in _cluster_lines(words, key="bottom"):
        texts = [w["text"] for w in sorted(line, key=lambda w: w["x0"])]
        if "Distributor" in texts and "Reseller" in texts:
            ordered = sorted(line, key=lambda w: w["x0"])
            starts["distributor"] = next(w["x0"] for w in ordered if w["text"] == "Distributor")
            starts["reseller"] = next(w["x0"] for w in ordered if w["text"] == "Reseller")
            end = next((w for w in ordered if w["text"] == "End"), None)
            ship = next((w for w in ordered if w["text"] == "SHIP"), None)
            if end and ship:
                starts["end_user"], starts["ship_to"] = end["x0"], ship["x0"]
                return starts
    return None


def _details_by_label(page) -> dict[str, str]:
    """The details block by its labels: below the column headings, each line's words are cut into the four columns by
    the headings' x positions, and 'Company Name: X' / 'Address: X' / 'City: X' ... give the value after the label."""
    words = page.extract_words()
    starts = _column_starts(words)
    if not starts:
        return {}
    ordered = sorted(starts.items(), key=lambda item: item[1])
    # the details block starts below the heading line (the one holding 'Distributor' and 'Reseller')
    heading_bottom = next(max(w["bottom"] for w in line) for line in _cluster_lines(words, key="bottom")
                          if {"Distributor", "Reseller"} <= {w["text"] for w in line})
    values: dict[str, str] = {}
    for line in _cluster_lines([w for w in words if w["top"] > heading_bottom], key="bottom"):
        for index, (column, x0) in enumerate(ordered):
            x1 = ordered[index + 1][1] if index + 1 < len(ordered) else float("inf")
            cell = [w["text"] for w in sorted(line, key=lambda w: w["x0"]) if x0 - 2 <= w["x0"] < x1 - 2]
            label = re.match(r"^(Company|Address|City|Postal|Contact|Tel|E-mail)\b[^:]*:\s*(.*)$", " ".join(cell))
            if label and label.group(2).strip():
                values.setdefault(f"{column}_{_DETAIL_LABEL_KEYS[label.group(1)]}", label.group(2).strip())
    return values


def _end_user_po_by_label(page) -> str:
    """'END USER PO  <value>': the value is whatever follows the label on its baseline, in any size."""
    for line in _cluster_lines(page.extract_words(), key="bottom"):
        text = " ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"]))
        match = re.search(r"END USER PO\s+(\S+)", text)
        if match:
            return match.group(1)
    return ""


def _items_by_label(page) -> list[dict]:
    """Line items found by their part number: a Rubrik SKU (R-letters then hyphenated code) starts a row, and the
    quantity, term, price and total are the numbers further along the same baseline, cut into columns by the
    table heading's x positions."""
    words = page.extract_words()
    heading = None
    for line in _cluster_lines(words, key="bottom"):
        texts = {w["text"]: w for w in line}
        if "Part" in texts and "Quantity" in texts and "TERM" in texts:
            heading = texts
            break
    if heading is None:
        return []
    price = next((w for w in words if w["text"] == "Price" and abs(w["bottom"] - heading["Part"]["bottom"]) < 3), None)
    total = next((w for w in words if w["text"] == "Total" and abs(w["bottom"] - heading["Part"]["bottom"]) < 3), None)
    if price is None or total is None:
        return []
    items: list[dict] = []
    for line in _cluster_lines([w for w in words if w["top"] > heading["Part"]["bottom"]], key="bottom"):
        ordered = sorted(line, key=lambda w: w["x0"])
        sku = ordered[0]["text"] if ordered else ""
        if not SKU_RE.match(sku):
            continue
        cell = lambda lo, hi: " ".join(w["text"] for w in ordered if lo - 2 <= w["x0"] < hi - 2)
        items.append({
            "part_number": sku,
            "description": cell(heading["Description"]["x0"], heading["Quantity"]["x0"]) if "Description" in heading else "",
            "qty": _plain_number(cell(heading["Quantity"]["x0"], heading["TERM"]["x0"])),
            "unit_cost": _plain_number(cell(price["x0"], total["x0"])),
            "pct_disc": "",
            "terms": cell(heading["TERM"]["x0"], heading["TERM"]["x0"] + 60) if re.match(r"^\d+$", cell(heading["TERM"]["x0"], heading["TERM"]["x0"] + 60)) else "",
        })
    return items


def default_contingency_note(fields: dict) -> str:
    """The closing sentence as the generator prints it for this quote number and date."""
    quote_number = str(fields.get("quote_number") or "").strip()
    quote_date = str(fields.get("quote_date") or "").strip()
    return f"Computer Gross Spa Accepts all additional terms on rubrik quote {quote_number} Dated on {quote_date}"


def parse_template(path: Path) -> dict:
    with open_pdf(path) as pdf:
        page = pdf.pages[0]
        fields = _parse_header(page)
        fields.update(_parse_billing(page))
        fields.update(_parse_details(page))
        fields.update(_parse_shipping(page))
        items = _parse_items(page)
        # A PO laid out differently from the stored sample leaves the position reads empty: fill from the labels.
        for key, value in _details_by_label(page).items():
            if not fields.get(key):
                fields[key] = value
        if not fields.get("end_user_po"):
            fields["end_user_po"] = _end_user_po_by_label(page)
        # The position read can also return the wrong rows on a differently laid-out table (the heading row, for one).
        # A real row has a numeric quantity; a heading or a stray cell does not. Any part number counts ('ONE-TIME-SPECIAL'
        # is a real line on the stored sample), so the test is the quantity, not the shape of the SKU.
        if not items or not all(re.match(r"^\d+(\.\d+)?$", item["qty"]) for item in items):
            items = _items_by_label(page) or items
    # The template prints the closing "... ACCEPTS ALL ADDITIONAL TERMS ..." sentence. The contingency
    # note starts as that sentence (as the generator prints it), and the form can edit or clear it.
    fields["contingency_note"] = default_contingency_note(fields)
    return {"fields": fields, "line_items": items}
