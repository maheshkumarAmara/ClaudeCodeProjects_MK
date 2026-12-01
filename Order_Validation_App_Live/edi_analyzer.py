"""ANSI X12 850 (Purchase Order) analyzer.

Reads an 850 line by line and checks it against a built-in rules table: for every segment, its position
in the transaction and in the file, which segments and which elements are mandatory, optional or
conditional, whether a segment may repeat, and the counts a valid file must carry (SE01, CTT01, GE01, IEA01).

Standard library only. No Streamlit and no Salesforce, so it can be tested on its own.

What the rules are
  The rules follow the X12 004010 850. A trading partner's implementation guide can make an optional element
  mandatory or the other way round, so every finding says which rule it came from ("X12" for the standard,
  "Rubrik" for what the pov_EDI skill needs). Read "Required" as "required by the X12 standard".
  The table is plain data (SEGMENT_RULES below); change it there if a partner differs.

Delimiters are read from the ISA header, never assumed: some partners use "~" between elements and "{" at the
end of a segment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------------------------------
# Rules table
# --------------------------------------------------------------------------------------------------
# Segment requirement designators, as in the X12 standard:
#   M = mandatory, O = optional, C = conditional (see the segment's note)
# Element designators: M, O, X (conditional / syntax rule), plus the length limits (min, max).

MANDATORY, OPTIONAL = "M", "O"

import edi_850_definitions as defs

# The element table is derived from edi_850_definitions.py (the published X12 004010 data), so the two never
# disagree. Shape kept from before: segment id -> [(element id, name, usage, min length, max length), ...]
# usage is M, O or C (C = conditional: see the segment's syntax rules). Composites have no length.
ELEMENTS = {
    sid: [(e["id"], e["name"], e["usage"], e["min"], e["max"]) for e in d["elements"]]
    for sid, d in defs.DEFINITIONS.items()
}
ELEMENT_TYPES = {e["id"]: e["type"] for d in defs.DEFINITIONS.values() for e in d["elements"]}
SYNTAX_RULES = {sid: d["rules"] for sid, d in defs.DEFINITIONS.items()}

# segment id -> (name, level, requirement in an 850, max repeats, purpose)
#   level:       "envelope" (ISA/GS/GE/IEA), "header" (before the first PO1), "detail" (PO1 loop), "summary" (CTT..SE)
#   requirement: "M" mandatory, "O" optional
#   max repeats: how many times X12 allows it at that level (None = unlimited)
SEGMENT_RULES = {
    "ISA": ("Interchange Control Header", "envelope", "M", 1, "Starts the interchange; carries the delimiters and sender / receiver IDs"),
    "GS": ("Functional Group Header", "envelope", "M", 1, "Starts the functional group (PO = purchase orders)"),
    "ST": ("Transaction Set Header", "header", "M", 1, "Starts one 850 and gives its control number"),
    "BEG": ("Beginning Segment for Purchase Order", "header", "M", 1, "PO number, PO date, purpose (original / change) and type"),
    "CUR": ("Currency", "header", "O", 1, "Currency of the order"),
    "REF": ("Reference Identification", "header", "O", 12, "Quote number, end-user PO, other references"),
    "PER": ("Administrative Communications Contact", "header", "O", 3, "Contact name, phone, email"),
    "ITD": ("Terms of Sale / Deferred Terms of Sale", "header", "O", 2, "Payment terms (net days)"),
    "FOB": ("F.O.B. Related Instructions", "header", "O", 1, "Who pays shipping and where title passes"),
    "DTM": ("Date/Time Reference", "header", "O", 10, "Requested ship / delivery / start / end dates"),
    "TD5": ("Carrier Details (Routing Sequence/Transit Time)", "header", "O", 12, "Carrier and routing"),
    "N1": ("Name", "header", "O", 200, "A party: bill-to, ship-to, buyer, seller, end user"),
    "N2": ("Additional Name Information", "header", "O", 2, "Extra name text for the party above"),
    "N3": ("Address Information", "header", "O", 2, "Street address lines for the party above"),
    "N4": ("Geographic Location", "header", "O", 1, "City, state, postal code, country for the party above"),
    "NTE": ("Note/Special Instruction", "header", "O", 100, "Free-text note"),
    "MSG": ("Message Text", "header", "O", 1000, "Free-text message"),
    "PO1": ("Baseline Item Data", "detail", "M", 100000, "One order line: quantity, price, product code"),
    "PID": ("Product/Item Description", "detail", "O", 1000, "Free-form line description"),
    "SLN": ("Subline Item Detail", "detail", "O", 1000, "Sub-line detail (informational here)"),
    "AMT": ("Monetary Amount", "detail", "O", 15, "Line or order total"),
    "CTT": ("Transaction Totals", "summary", "O", 1, "Number of PO1 lines (and a hash total)"),
    "SE": ("Transaction Set Trailer", "summary", "M", 1, "Closes the 850 and counts its segments"),
    "GE": ("Functional Group Trailer", "envelope", "M", 1, "Closes the functional group and counts its 850s"),
    "IEA": ("Interchange Control Trailer", "envelope", "M", 1, "Closes the interchange and counts its groups"),
}

# What the Rubrik pov_EDI skill needs, beyond X12 (kept with the definitions)
RUBRIK_NEEDS = defs.RUBRIK_NEEDS

# Where a segment is expected relative to the others in a transaction
ORDER_IN_TRANSACTION = ["ST", "BEG", "CUR", "REF", "PER", "ITD", "FOB", "DTM", "TD5", "N1", "N2", "N3", "N4",
                        "NTE", "MSG", "PO1", "PID", "SLN", "AMT", "CTT", "SE"]
_RANK = {sid: i for i, sid in enumerate(ORDER_IN_TRANSACTION)}

# Qualifier meanings, so a row says "ST = Ship-to" rather than just "ST"
PARTY_CODES = {"BT": "Bill-to (distributor)", "ST": "Ship-to", "BY": "Buyer", "SE": "Seller", "SU": "Supplier",
               "VN": "Vendor", "EN": "End user", "EU": "End user", "CN": "Consignee"}
REF_CODES = {"CO": "Customer order (end-user PO)", "EU": "End-user reference", "PO": "Purchase order", "CR": "Customer reference",
             "QN": "Quote number", "IA": "Vendor ID", "PY": "Payer ID", "CA": "Carrier", "TE": "Term"}
DTM_CODES = {"002": "Delivery requested", "010": "Requested ship", "036": "Expiration", "037": "Ship not before",
             "038": "Ship not after", "118": "Requested", "196": "Start", "197": "End"}
PRODUCT_QUALIFIERS = {"VP": "Vendor part", "MG": "Manufacturer part", "VC": "Vendor catalog", "SK": "SKU", "UP": "UPC",
                      "BP": "Buyer part", "IN": "Buyer item", "CB": "Buyer catalog"}


# --------------------------------------------------------------------------------------------------
# Result types
# --------------------------------------------------------------------------------------------------

@dataclass
class Element:
    ref: str            # "BEG03"
    name: str
    requirement: str    # "M", "O", "C" (conditional) or "?" for an element X12 does not define here
    value: str
    status: str         # OK, MISSING, OPTIONAL-EMPTY, TOO-SHORT, TOO-LONG, EXTRA
    note: str = ""
    type: str = ""      # ID, AN, DT, TM, N0, N2, R, Comp ("" for an element the table does not define)


@dataclass
class Segment:
    position: int               # 1-based position in the file
    tx_position: int            # 1-based position inside its ST..SE (0 outside a transaction)
    seg_id: str
    raw: str
    values: list                # elements after the segment id, as text
    name: str
    requirement: str            # M / O
    elements: list              # list[Element]
    issues: list = field(default_factory=list)   # list[dict(level, message)]
    detail: str = ""            # plain-language reading, e.g. "Ship-to: ACME INC"
    loop: str = ""              # "Header", "N1 loop: ST", "Line 3", ...

    @property
    def worst(self) -> str:
        levels = [i["level"] for i in self.issues]
        return "ERROR" if "ERROR" in levels else "WARNING" if "WARNING" in levels else "OK"


@dataclass
class Transaction:
    control_number: str
    segments: list
    declared_count: int | None      # SE01
    actual_count: int               # ST..SE inclusive
    declared_lines: int | None      # CTT01
    actual_lines: int               # PO1 count
    po_number: str = ""
    po_date: str = ""
    issues: list = field(default_factory=list)


@dataclass
class Analysis:
    ok_to_read: bool
    fatal: str
    element_sep: str
    sub_sep: str
    segment_term: str
    segments: list
    transactions: list
    envelope_issues: list
    segment_counts: dict

    def all_issues(self) -> list:
        out = []
        for seg in self.segments:
            for i in seg.issues:
                out.append({**i, "position": seg.position, "segment": seg.seg_id})
        for i in self.envelope_issues:
            out.append({**i, "position": 0, "segment": ""})
        for tx in self.transactions:
            for i in tx.issues:
                out.append({**i, "position": 0, "segment": "SE/CTT"})
        return out


# --------------------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------------------

def read_delimiters(text: str):
    """(element separator, sub-element separator, segment terminator) from the 106-character ISA header.

    Returns (None, None, None) and sets nothing else when the text is not an ISA header.
    """
    if len(text) < 106 or not text.startswith("ISA"):
        return None, None, None
    return text[3], text[104], text[105]


def split_segments(text: str, element_sep: str, segment_term: str) -> list:
    """Segments as strings. The file may be one line or one segment per line; line breaks are not part of a segment."""
    cleaned = text.replace("\r", "").replace("\n", "") if segment_term not in ("\n", "\r") else text
    parts = cleaned.split(segment_term)
    return [p.strip() for p in parts if p.strip()]


# Elements whose type is checked more strictly elsewhere (as an error), so the generic check does not repeat it
_TYPE_CHECKED_ELSEWHERE = {"PO102", "PO104"}

_TYPE_PATTERNS = {
    "N0": (r"-?\d+", "a whole number"),
    "N2": (r"-?\d+", "a number (2 decimals are implied, so no decimal point)"),
    "R": (r"-?\d+(\.\d+)?", "a number"),
    "DT": (r"\d{6}|\d{8}", "a date (YYMMDD or CCYYMMDD)"),
    "TM": (r"\d{4}|\d{6}|\d{7,8}", "a time (HHMM, HHMMSS or HHMMSSDD)"),
}


def _element_checks(seg_id: str, values: list):
    """Checks every defined element of a segment: present when mandatory, right length and type, and the
    segment's syntax rules (at least one of ..., if ... then ...)."""
    spec = ELEMENTS.get(seg_id)
    if not spec:
        return [Element(f"{seg_id}{i + 1:02d}", "", "?", v, "OK" if v else "OPTIONAL-EMPTY") for i, v in enumerate(values)], []
    elements, issues = [], []
    by_ref = {ref: (name, req, lo, hi) for ref, name, req, lo, hi in spec}
    highest = 0
    for i, v in enumerate(values):
        ref = f"{seg_id}{i + 1:02d}"
        highest = i + 1
        if ref not in by_ref:
            elements.append(Element(ref, "(not defined for this segment here)", "?", v, "EXTRA" if v else "OPTIONAL-EMPTY",
                                    "Element is not in the 850 definition used here" if v else ""))
            continue
        name, req, lo, hi = by_ref[ref]
        typ = ELEMENT_TYPES.get(ref, "")
        if not v:
            if req == "M":
                elements.append(Element(ref, name, req, v, "MISSING", "Mandatory element is empty", typ))
                issues.append({"level": "ERROR", "message": f"{ref} ({name}) is mandatory but empty"})
            else:
                elements.append(Element(ref, name, req, v, "OPTIONAL-EMPTY", "", typ))
        elif lo is not None and len(v) < lo:
            elements.append(Element(ref, name, req, v, "TOO-SHORT", f"Minimum length {lo}", typ))
            issues.append({"level": "WARNING", "message": f"{ref} ({name}) is {len(v)} long; minimum is {lo}"})
        elif hi is not None and len(v) > hi:
            elements.append(Element(ref, name, req, v, "TOO-LONG", f"Maximum length {hi}", typ))
            issues.append({"level": "ERROR", "message": f"{ref} ({name}) is {len(v)} long; maximum is {hi}"})
        else:
            pattern = None if ref in _TYPE_CHECKED_ELSEWHERE else _TYPE_PATTERNS.get(typ)
            if pattern and not re.fullmatch(pattern[0], v):
                elements.append(Element(ref, name, req, v, "OK", f"Expected {pattern[1]}", typ))
                issues.append({"level": "WARNING", "message": f"{ref} ({name}) is '{v}'; type {typ} should be {pattern[1]}"})
            else:
                elements.append(Element(ref, name, req, v, "OK", "", typ))
    # mandatory elements that are not there at all (segment ended early)
    for ref, (name, req, lo, hi) in by_ref.items():
        idx = int(ref[len(seg_id):])
        if idx > highest and req == "M":
            elements.append(Element(ref, name, req, "", "MISSING", "Mandatory element is absent (segment ends before it)", ELEMENT_TYPES.get(ref, "")))
            issues.append({"level": "ERROR", "message": f"{ref} ({name}) is mandatory but the segment ends before it"})
    issues.extend(_syntax_rule_issues(seg_id, values))
    return elements, issues


def _rule_text(seg_id: str, rule: str) -> str:
    """A syntax rule, in words. rule is like P0304, R0203, C0302 or L03040513."""
    kind, digits = rule[0], [int(rule[i:i + 2]) for i in range(1, len(rule), 2)]
    n = lambda k: f"{seg_id}{k:02d}"
    if kind == "R":
        return "at least one of " + ", ".join(n(k) for k in digits) + " is required"
    if kind == "P":
        return f"if either {n(digits[0])} or {n(digits[1])} is present, both are required"
    if kind == "C":
        return f"if {n(digits[0])} is present, {n(digits[1])} is required"
    if kind == "L":
        return f"if {n(digits[0])} is present, at least one of " + ", ".join(n(k) for k in digits[1:]) + " is required"
    if kind == "E":
        return "only one of " + ", ".join(n(k) for k in digits) + " may be present"
    return rule


def _syntax_rule_issues(seg_id: str, values: list) -> list:
    """The X12 syntax rules of a segment, checked against its values. Failures are warnings (a trading partner's
    guide can differ), except the few listed in edi_850_definitions.ERROR_RULES."""
    out = []
    has = lambda k: len(values) >= k and bool(values[k - 1])
    for rule in SYNTAX_RULES.get(seg_id, []):
        kind, digits = rule[0], [int(rule[i:i + 2]) for i in range(1, len(rule), 2)]
        broken = False
        if kind == "R":
            broken = not any(has(k) for k in digits)
        elif kind == "P":
            broken = any(has(k) for k in digits) and not all(has(k) for k in digits)
        elif kind == "C":
            broken = has(digits[0]) and not has(digits[1])
        elif kind == "L":
            broken = has(digits[0]) and not any(has(k) for k in digits[1:])
        if broken:
            level = "ERROR" if rule in defs.ERROR_RULES.get(seg_id, set()) else "WARNING"
            out.append({"level": level, "message": f"{seg_id} syntax rule {rule}: {_rule_text(seg_id, rule)}"})
    return out


def _describe(seg_id: str, v: list) -> str:
    """A short plain-language reading of a segment, for the table."""
    g = lambda i: v[i] if len(v) > i else ""
    if seg_id == "BEG":
        return f"PO {g(2)} dated {_date(g(4))} (purpose {g(0)}, type {g(1)})"
    if seg_id == "N1":
        return f"{PARTY_CODES.get(g(0), g(0))}: {g(1)}" + (f" [{g(3)}]" if g(3) else "")
    if seg_id == "N3":
        return ", ".join(x for x in v if x)
    if seg_id == "N4":
        return ", ".join(x for x in (g(0), g(1), g(2), g(3)) if x)
    if seg_id == "REF":
        return f"{REF_CODES.get(g(0), g(0))}: {g(1)}" + (f" ({g(2)})" if g(2) else "")
    if seg_id == "DTM":
        return f"{DTM_CODES.get(g(0), g(0))}: {_date(g(1))}"
    if seg_id == "PO1":
        pairs = [(v[i], v[i + 1]) for i in range(5, len(v) - 1, 2)]
        code = next((f"{PRODUCT_QUALIFIERS.get(q, q)} {val}" for q, val in pairs if q in PRODUCT_QUALIFIERS), "")
        return f"Line {g(0) or '?'}: qty {g(1)} {g(2)} at {g(3)}" + (f", {code}" if code else "")
    if seg_id == "PID":
        return g(4)
    if seg_id == "PER":
        return ", ".join(x for x in (g(1), g(3), g(5)) if x)
    if seg_id == "ITD":
        return f"Net {g(6)} days" if g(6) else g(11)
    if seg_id == "AMT":
        return f"Amount {g(0)}: {g(1)}"
    if seg_id == "CTT":
        return f"{g(0)} line item(s)"
    if seg_id == "SE":
        return f"{g(0)} segments, transaction {g(1)}"
    if seg_id == "CUR":
        return f"Currency {g(1)}"
    if seg_id == "ST":
        return f"Transaction set {g(0)}, control {g(1)}"
    if seg_id == "GS":
        return f"Group {g(0)}, control {g(5)}, version {g(7)}"
    if seg_id in ("GE", "IEA"):
        return f"{g(0)} included, control {g(1)}"
    if seg_id == "ISA":
        return f"From {g(5).strip()} to {g(7).strip()}, {'test' if g(14) == 'T' else 'production' if g(14) == 'P' else g(14)}"
    if seg_id == "NTE" or seg_id == "MSG":
        return g(1) if seg_id == "NTE" else g(0)
    return ""


def _date(s: str) -> str:
    if re.fullmatch(r"\d{8}", s or ""):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if re.fullmatch(r"\d{6}", s or ""):
        return f"20{s[:2]}-{s[2:4]}-{s[4:]}"
    return s


def _valid_date(s: str) -> bool:
    from datetime import datetime
    try:
        datetime.strptime(s, "%Y%m%d")
        return True
    except ValueError:
        return False


def analyze(raw) -> Analysis:
    """Analyze an X12 850. raw is bytes or text. Never raises on a bad file; look at ok_to_read / fatal."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return _fatal("The file is not text, so it is not an X12 file.")
    else:
        text = raw
    text = text.lstrip()

    elem_sep, sub_sep, term = read_delimiters(text)
    if elem_sep is None:
        return _fatal("The file does not start with a 106-character ISA header, so it is not an X12 file.")
    if len({elem_sep, sub_sep, term}) < 3 or any(c.isalnum() for c in (elem_sep, term)):
        return _fatal("The ISA header's separators are not usable (they must be three different, non-alphanumeric characters).")

    raw_segments = split_segments(text, elem_sep, term)
    segments: list = []
    envelope_issues: list = []
    transactions: list = []
    counts: dict = {}

    tx_segments: list = []
    in_tx = False
    seen_detail = False
    last_rank = -1
    n1_loop = ""
    line_no = 0

    for pos, seg_text in enumerate(raw_segments, start=1):
        parts = seg_text.split(elem_sep)
        seg_id = parts[0].strip().upper()
        values = parts[1:]
        # sub-element separator is data inside an element, not a split point
        counts[seg_id] = counts.get(seg_id, 0) + 1

        name, level, req, max_rep, _purpose = SEGMENT_RULES.get(seg_id, ("(not part of the 850 definition used here)", "?", "O", None, ""))
        elements, issues = _element_checks(seg_id, values)

        if seg_id not in SEGMENT_RULES:
            issues.append({"level": "WARNING", "message": f"Segment {seg_id} is not part of the 850 definition used here; it may be partner-specific"})

        # ---- position / order inside a transaction
        loop = "Envelope"
        tx_pos = 0
        if seg_id == "ST":
            in_tx, seen_detail, last_rank, line_no, n1_loop = True, False, -1, 0, ""
            tx_segments = []
        if in_tx:
            tx_pos = len(tx_segments) + 1
            rank = _RANK.get(seg_id)
            if seg_id == "PO1":
                seen_detail = True
                line_no += 1
                loop = f"Line {values[0] if values and values[0] else line_no}"
            elif seen_detail:
                loop = f"Line {line_no}" if seg_id in ("PID", "SLN", "AMT", "REF", "DTM", "NTE", "MSG") else "Summary"
            else:
                loop = "Header"
            if seg_id == "N1":
                n1_loop = f"N1 loop: {PARTY_CODES.get(values[0] if values else '', values[0] if values else '?')}"
            if seg_id in ("N1", "N2", "N3", "N4") or (seg_id == "PER" and n1_loop and not seen_detail):
                loop = n1_loop or loop
            elif seg_id in ("REF", "DTM", "NTE", "MSG", "PER", "ITD", "FOB", "TD5", "CUR") and not seen_detail:
                n1_loop = ""
            # N1 (a party loop) and PO1 (a line loop) repeat, and each repetition legitimately starts again with
            # N1 or PO1 after the segments of the previous one. So those two are never "out of order"; they only
            # reset the position. Everything else must not come before a segment that normally follows it.
            if seg_id in ("N1", "PO1"):
                last_rank = rank if rank is not None else last_rank
            elif rank is not None and rank < last_rank and seg_id not in ("REF", "DTM", "NTE", "MSG", "PER", "N2", "N3", "N4", "PID", "SLN", "AMT"):
                issues.append({"level": "WARNING", "message": f"{seg_id} comes after a segment that normally follows it (expected order: {' > '.join(ORDER_IN_TRANSACTION[:ORDER_IN_TRANSACTION.index('PO1') + 1])} ...)"})
            if rank is not None and seg_id not in ("N1", "PO1"):
                last_rank = max(last_rank, rank)
        elif seg_id in ("GS", "ISA", "GE", "IEA"):
            loop = "Envelope"
        else:
            issues.append({"level": "ERROR", "message": f"{seg_id} appears outside an ST..SE transaction"})

        # ---- repeats and per-segment content rules
        seg_obj = Segment(pos, tx_pos, seg_id, seg_text, values, name, req, elements, issues, _describe(seg_id, values), loop)
        segments.append(seg_obj)
        if in_tx:
            tx_segments.append(seg_obj)

        if seg_id == "DTM" and len(values) > 1 and re.fullmatch(r"\d{8}", values[1] or "") and not _valid_date(values[1]):
            issues.append({"level": "ERROR", "message": f"DTM02 '{values[1]}' is not a valid CCYYMMDD date"})
        if seg_id == "BEG":
            if len(values) > 4 and re.fullmatch(r"\d{8}", values[4] or "") and not _valid_date(values[4]):
                issues.append({"level": "ERROR", "message": f"BEG05 '{values[4]}' is not a valid CCYYMMDD date"})
            if values and values[0] not in ("00", "01", "05", "07", "13", "22", "") :
                issues.append({"level": "WARNING", "message": f"BEG01 purpose code '{values[0]}' is unusual (00 original, 05 replace, 01 cancel)"})
        if seg_id == "PO1":
            _check_po1(seg_obj, values)
        # REF needs REF02 or REF03, N1 needs a name or an ID, DTM needs a date: these are the syntax rules
        # R0203 / R0203 / R020305, reported by _element_checks as ERROR (see edi_850_definitions.ERROR_RULES).

        # ---- close a transaction
        if seg_id == "SE" and in_tx:
            first_st = next((s for s in tx_segments if s.seg_id == "ST"), None)
            ctrl = first_st.values[1] if first_st and len(first_st.values) > 1 else ""
            beg = next((s for s in tx_segments if s.seg_id == "BEG"), None)
            ctt = next((s for s in tx_segments if s.seg_id == "CTT"), None)
            declared = _to_int(values[0] if values else "")
            lines = sum(1 for s in tx_segments if s.seg_id == "PO1")
            tx = Transaction(
                control_number=ctrl, segments=list(tx_segments), declared_count=declared, actual_count=len(tx_segments),
                declared_lines=_to_int(ctt.values[0]) if ctt and ctt.values else None, actual_lines=lines,
                po_number=beg.values[2] if beg and len(beg.values) > 2 else "",
                po_date=_date(beg.values[4]) if beg and len(beg.values) > 4 else "",
            )
            if declared is not None and declared != len(tx_segments):
                tx.issues.append({"level": "ERROR", "message": f"SE01 says {declared} segments but the transaction (ST to SE) has {len(tx_segments)}"})
            if len(values) > 1 and ctrl and values[1] != ctrl:
                tx.issues.append({"level": "ERROR", "message": f"SE02 '{values[1]}' does not match the ST02 control number '{ctrl}'"})
            if ctt is not None and tx.declared_lines is not None and tx.declared_lines != lines:
                tx.issues.append({"level": "ERROR", "message": f"CTT01 says {tx.declared_lines} line items but there are {lines} PO1 segments"})
            if ctt is None:
                tx.issues.append({"level": "WARNING", "message": "No CTT segment: the line count cannot be cross-checked (optional in X12, but common)"})
            if lines == 0:
                tx.issues.append({"level": "ERROR", "message": "The transaction has no PO1 line items"})
            if beg is None:
                tx.issues.append({"level": "ERROR", "message": "The transaction has no BEG segment"})
            transactions.append(tx)
            in_tx = False

    _check_envelope(segments, transactions, envelope_issues, counts)
    _check_repeats(transactions)

    return Analysis(True, "", elem_sep, sub_sep, term, segments, transactions, envelope_issues, counts)


def _check_po1(seg: Segment, v: list):
    qty = v[1] if len(v) > 1 else ""
    price = v[3] if len(v) > 3 else ""
    if qty and not _is_number(qty):
        seg.issues.append({"level": "ERROR", "message": f"PO102 quantity '{qty}' is not a number"})
    if price and not _is_number(price):
        seg.issues.append({"level": "ERROR", "message": f"PO104 unit price '{price}' is not a number"})
    if not qty:
        seg.issues.append({"level": "ERROR", "message": "PO102 quantity is empty (Rubrik needs it)"})
    if not price:
        seg.issues.append({"level": "WARNING", "message": "PO104 unit price is empty (Rubrik needs it)"})
    pairs = [(v[i], v[i + 1]) for i in range(5, len(v) - 1, 2)]
    if not any(q for q, _ in pairs):
        seg.issues.append({"level": "ERROR", "message": "No product ID pair (PO106/PO107 or later) on this line"})
    else:
        for q, val in pairs:
            if q and not val:
                seg.issues.append({"level": "ERROR", "message": f"Product ID qualifier {q} has no value after it"})
            if q and q not in PRODUCT_QUALIFIERS:
                seg.issues.append({"level": "WARNING", "message": f"Product ID qualifier '{q}' is not one the Rubrik check reads (VP, MG, VC, SK, UP, BP, IN, CB)"})
    if len(v) > 5 and (len(v) - 5) % 2 == 1:
        seg.issues.append({"level": "WARNING", "message": "Product ID qualifier/value pairs are unbalanced (a qualifier has no value)"})


def _check_repeats(transactions: list):
    for tx in transactions:
        header = [s for s in tx.segments if s.loop == "Header" or s.loop.startswith("N1 loop")]
        per_id: dict = {}
        for s in header:
            per_id[s.seg_id] = per_id.get(s.seg_id, 0) + 1
        for sid, n in per_id.items():
            rule = SEGMENT_RULES.get(sid)
            if rule and rule[3] is not None and sid not in ("N2", "N3", "N4", "PER") and n > rule[3]:
                tx.issues.append({"level": "ERROR", "message": f"{sid} appears {n} times in the header; X12 allows at most {rule[3]}"})
        n1s = [s for s in tx.segments if s.seg_id == "N1"]
        seen = {}
        for s in n1s:
            q = s.values[0] if s.values else ""
            seen[q] = seen.get(q, 0) + 1
        for q, n in seen.items():
            if n > 1:
                tx.issues.append({"level": "WARNING", "message": f"N1 qualifier {q} ({PARTY_CODES.get(q, q)}) appears {n} times"})
        for want in ("ST", "BT"):
            if want not in seen:
                tx.issues.append({"level": "WARNING", "message": f"No N1 party with qualifier {want} ({PARTY_CODES[want]}); the Rubrik check reads it"})
        for s in tx.segments:
            if s.seg_id == "PER" and s.loop == "Header":
                pass


def _check_envelope(segments, transactions, issues, counts):
    ids = [s.seg_id for s in segments]
    for sid in ("ISA", "GS", "GE", "IEA"):
        if sid not in ids:
            issues.append({"level": "ERROR", "message": f"Missing {sid} ({SEGMENT_RULES[sid][0]})"})
    if ids and ids[0] != "ISA":
        issues.append({"level": "ERROR", "message": "The first segment must be ISA"})
    if ids and ids[-1] != "IEA":
        issues.append({"level": "ERROR", "message": "The last segment must be IEA"})
    sts = counts.get("ST", 0)
    ses = counts.get("SE", 0)
    if sts != ses:
        issues.append({"level": "ERROR", "message": f"{sts} ST segment(s) but {ses} SE segment(s)"})
    isa = next((s for s in segments if s.seg_id == "ISA"), None)
    iea = next((s for s in segments if s.seg_id == "IEA"), None)
    gs = next((s for s in segments if s.seg_id == "GS"), None)
    ge = next((s for s in segments if s.seg_id == "GE"), None)
    if ge and ge.values and _to_int(ge.values[0]) is not None and _to_int(ge.values[0]) != sts:
        issues.append({"level": "ERROR", "message": f"GE01 says {ge.values[0]} transaction set(s) but the file has {sts}"})
    if gs and ge and len(gs.values) > 5 and len(ge.values) > 1 and gs.values[5] != ge.values[1]:
        issues.append({"level": "ERROR", "message": f"GE02 '{ge.values[1]}' does not match the GS06 group control number '{gs.values[5]}'"})
    if iea and iea.values and _to_int(iea.values[0]) is not None and _to_int(iea.values[0]) != counts.get("GS", 0):
        issues.append({"level": "ERROR", "message": f"IEA01 says {iea.values[0]} functional group(s) but the file has {counts.get('GS', 0)}"})
    if isa and iea and len(isa.values) > 12 and len(iea.values) > 1 and isa.values[12] != iea.values[1]:
        issues.append({"level": "ERROR", "message": f"IEA02 '{iea.values[1]}' does not match the ISA13 control number '{isa.values[12]}'"})
    if gs and gs.values and gs.values[0] != "PO":
        issues.append({"level": "ERROR", "message": f"GS01 is '{gs.values[0]}'; an 850 purchase order group uses 'PO'"})
    for tx in transactions:
        st = next((s for s in tx.segments if s.seg_id == "ST"), None)
        if st and st.values and st.values[0] != "850":
            tx.issues.append({"level": "ERROR", "message": f"ST01 is '{st.values[0]}', not 850; this is not a purchase order"})
    if isa and len(isa.raw) > 3:
        pass


def _fatal(message: str) -> Analysis:
    return Analysis(False, message, "", "", "", [], [], [], {})


def _to_int(s: str):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _is_number(s: str) -> bool:
    return bool(re.fullmatch(r"-?\d+(\.\d+)?", s or ""))


# --------------------------------------------------------------------------------------------------
# Helpers for the page
# --------------------------------------------------------------------------------------------------

def segment_table(analysis: Analysis) -> list:
    """One row per segment, ready for a table."""
    rows = []
    for s in analysis.segments:
        rows.append({
            "File pos": s.position,
            "Tx pos": s.tx_position or None,   # None, not "": keeps the column numeric
            "Segment": s.seg_id,
            "Name": s.name,
            "Required": {"M": "Required", "O": "Optional"}.get(s.requirement, s.requirement),
            "Loop / section": s.loop,
            "Reads as": s.detail,
            "Elements": len([e for e in s.elements if e.value]),
            "Result": s.worst,
            "Issues": "; ".join(i["message"] for i in s.issues),
        })
    return rows


def element_table(seg: Segment) -> list:
    """One row per element of a segment: what it is, required or optional, its value and whether it is fine."""
    rows = []
    for e in seg.elements:
        why = RUBRIK_NEEDS.get(seg.seg_id, {}).get(e.ref, "")
        rows.append({
            "Element": e.ref,
            "Name": e.name,
            "Required": {"M": "Required", "O": "Optional", "C": "Conditional", "?": "—"}.get(e.requirement, e.requirement),
            "Type": e.type,
            "Value": e.value,
            "Status": {"OK": "OK", "MISSING": "MISSING", "OPTIONAL-EMPTY": "Empty (optional)", "TOO-SHORT": "Too short",
                       "TOO-LONG": "Too long", "EXTRA": "Not defined"}.get(e.status, e.status),
            "Note": (e.note + ("; " if e.note and why else "") + (f"Rubrik reads this as: {why}" if why else "")),
        })
    return rows


def summary(analysis: Analysis) -> dict:
    issues = analysis.all_issues()
    return {
        "segments": len(analysis.segments),
        "transactions": len(analysis.transactions),
        "lines": sum(t.actual_lines for t in analysis.transactions),
        "errors": sum(1 for i in issues if i["level"] == "ERROR"),
        "warnings": sum(1 for i in issues if i["level"] == "WARNING"),
        "segment_counts": dict(sorted(analysis.segment_counts.items(), key=lambda kv: (_RANK.get(kv[0], 99), kv[0]))),
    }


def rules_reference() -> list:
    """The rules table as rows, for the page's reference tab."""
    rows = []
    for sid in ("ISA", "GS", *ORDER_IN_TRANSACTION, "GE", "IEA"):
        if sid not in SEGMENT_RULES:
            continue
        name, level, req, max_rep, purpose = SEGMENT_RULES[sid]
        rows.append({
            "Segment": sid, "Name": name, "Section": level.title(),
            "Required": "Required" if req == "M" else "Optional",
            "Max repeats": max_rep if max_rep is not None else "unlimited",
            "Purpose": purpose,
            "Mandatory elements": ", ".join(r for r, _n, rq, _lo, _hi in ELEMENTS.get(sid, []) if rq == "M"),
        })
    return rows


# --------------------------------------------------------------------------------------------------
# Template: the reference layout (header, a row per segment, a row per element)
# --------------------------------------------------------------------------------------------------

TEMPLATE_COLUMNS = ["Element ID", "Element Name", "Usage", "Type", "Length", "Description"]
USAGE_LABEL = {"M": "M", "O": "O", "C": "C"}


def _length_text(e: dict) -> str:
    """Length as min/max, like 2/2 or 1/22. A composite has none."""
    return "" if e["min"] is None else f'{e["min"]}/{e["max"]}'


def _first_segment(analysis: Analysis, seg_id: str):
    return next((s for s in analysis.segments if s.seg_id == seg_id), None)


def _element_status(e: dict, seg, rubrik: bool) -> tuple:
    """(value, status) of one element in the first occurrence of its segment in the file.

    Found     = it has a value.
    Missing   = it is mandatory (or a Rubrik-needed field) and has no value.
    Not used  = it is optional or conditional and empty, or the segment is not in the file.
    """
    if seg is None:
        return "", "Segment not in file"
    idx = int(e["id"][len(seg.seg_id):]) - 1
    value = seg.values[idx] if idx < len(seg.values) else ""
    if value:
        return value, "Found"
    if e["usage"] == "M":
        return "", "Missing"
    if rubrik and e["id"] not in defs.RUBRIK_FALLBACKS:
        return "", "Missing (Rubrik reads it)"
    return "", "Not used"


def template_rows(analysis: Analysis | None = None, segments: list | None = None) -> list:
    """The template as an ordered list of rows. Each row is a dict with kind "header", "segment" or "element".

    Without an analysis it is the blank reference. With one, each element row also carries the Value found in
    the first occurrence of that segment in the file and a Status (Found / Missing / Not used), and the segment
    row shows that segment's raw text as its example, with the segment's position in the file.
    segments limits it to those segment ids (the order stays that of the template).
    """
    filled = analysis is not None and analysis.ok_to_read
    rows = [{"kind": "header", "cells": TEMPLATE_COLUMNS + (["Value in file", "Status"] if filled else [])}]
    for sid in defs.TEMPLATE_ORDER:
        if segments and sid not in segments:
            continue
        d = defs.DEFINITIONS[sid]
        seg = _first_segment(analysis, sid) if filled else None
        example = d["example"]
        position = ""
        if filled and seg is not None:
            example = seg.raw
            position = f"File position {seg.position}" + (f", position {seg.tx_position} in its order" if seg.tx_position else "")
        elif filled:
            position = "Not in this file"
        rules = [f"{r}: {_rule_text(sid, r)}" for r in d["rules"]]
        rows.append({
            "kind": "segment", "segment": sid, "name": d["name"], "purpose": d["purpose"],
            "example": example, "position": position, "syntax_rules": rules,
            "present": (seg is not None) if filled else None,
        })
        for e in d["elements"]:
            rubrik = defs.RUBRIK_NEEDS.get(sid, {}).get(e["id"], "")
            desc = e["desc"] + (f"  [Rubrik reads this as: {rubrik}]" if rubrik else "")
            row = {
                "kind": "element", "segment": sid, "id": e["id"], "name": e["name"], "usage": USAGE_LABEL[e["usage"]],
                "type": e["type"], "length": _length_text(e), "description": desc, "rubrik": bool(rubrik),
            }
            if filled:
                row["value"], row["status"] = _element_status(e, seg, bool(rubrik))
            rows.append(row)
    return rows


def template_table(analysis: Analysis | None = None, segments: list | None = None) -> list:
    """The template flattened to plain rows for a table or a data frame (segment rows are one-cell banners)."""
    out = []
    for r in template_rows(analysis, segments):
        if r["kind"] == "header":
            continue
        if r["kind"] == "segment":
            out.append({"Element ID": f'{r["segment"]} - {r["name"]}', "Element Name": "", "Usage": "", "Type": "", "Length": "",
                        "Description": r["purpose"], **({"Value in file": r["example"], "Status": r["position"]} if analysis is not None and analysis.ok_to_read else {})})
        else:
            out.append({"Element ID": r["id"], "Element Name": r["name"], "Usage": r["usage"], "Type": r["type"], "Length": r["length"],
                        "Description": r["description"], **({"Value in file": r["value"], "Status": r["status"]} if "value" in r else {})})
    return out
