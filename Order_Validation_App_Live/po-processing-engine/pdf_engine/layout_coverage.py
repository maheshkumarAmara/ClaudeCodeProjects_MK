"""Which fields a distributor's layout is expected to fill, checked against the order JSON.

layout_coverage.json lists, per layout, the header and line fields that layout maps to a
printed value (generated from the PO extraction agent's layout files). `check()` reads the
JSON with the same helpers Compare PDF & JSON uses and reports:

  missed      a field the layout maps that is empty in the JSON ("Must" fields are errors,
              "Optional" ones are information: many valid POs leave them blank)
  unexpected  a field that is filled although the layout does not map it. Only reported for
              MAPPED layouts: for an INFERRED layout (rebuilt from notes and regexes, never
              marked up by the business) a field that is not listed often just is not mapped yet
  line_gaps   a mapped line field that is empty on a line (a null term on hardware is fine)

It looks at empty versus filled, not at whether a value is right.
"""

import json
from pathlib import Path

from . import compare, field_map

DATA_PATH = Path(__file__).with_name("layout_coverage.json")

STATUS_MAPPED = "MAPPED"
SEV_MISSED = "missed"
SEV_INFO = "info"
# A header row's side for a Must field the PDF parser returned no value for: it cannot be checked.
PDF_UNCHECKED = "pdf_unchecked"
UNCHECKED_COMMENT = "Must field: the PDF parser returned no value for it, so it could not be checked against the JSON."

# The agent's field names that the app's mapping sheet knows under a different name.
_REQUIREMENT_ALIASES = {
    "Total_Amount": "Total_Amount_Raw",
    "Quantity": "Quantity_Raw",
    "Unit_Price": "Unit_Price_Raw",
}
# Line fields, with the keys compare.load_json_lines understands for each.
_LINE_KEYS = {
    "Product_Name": "sku",
    "Quantity": "qty",
    "Unit_Price": "unit_cost",
    "Subscription_Term": "terms",
    "Total_Price": "amount",
}
# SKU families that are hardware: a hardware line has no subscription term.
_HARDWARE_PREFIXES = ("RH-", "RC-", "RBK-", "RHA-")

_DATA: dict | None = None


def _data() -> dict:
    global _DATA
    if _DATA is None:
        _DATA = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return _DATA


def layout_for(slug: str) -> dict | None:
    """The layout entry for an app distributor slug, with its id added; None if the slug is unknown."""
    data = _data()
    layout_id = data["slug_to_layout"].get(slug)
    layout = data["layouts"].get(layout_id) if layout_id else None
    return {"layout_id": layout_id, **layout} if layout else None


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _requirement(field: str) -> str:
    """Must / Optional / Not required for a header field, from the business's mapping sheet."""
    mapping = field_map.header_mapping(field, _REQUIREMENT_ALIASES.get(field, field))
    return mapping["requirement"] if mapping else field_map.REQ_OPTIONAL


def _names(field: str) -> tuple[str, ...]:
    """Every name a header field goes by: its own, and the mapping sheet's name for it if that differs."""
    alias = _REQUIREMENT_ALIASES.get(field)
    return (field, alias) if alias else (field,)


def pdf_unchecked_must_fields(header: list[dict], data, slug: str) -> list[dict]:
    """Header rows for the Must fields this layout maps that the PDF side gave no value for, so Compare could not
    check them. `header` is Compare's header rows: a field counts as checked when a row with a PDF value maps to it.
    A row Compare already lists as 'only in JSON' is relabelled in place; a field missing from both is appended."""
    layout = layout_for(slug)
    if layout is None:
        return []
    read = {row["mapping"]["json_field"] for row in header
            if row.get("mapping") and not _empty(row.get("pdf"))}
    json_values = _header_values(data)
    rows = []
    for field in layout["header_fields"]:
        mapping = field_map.header_mapping(field, _REQUIREMENT_ALIASES.get(field, field))
        canonical = mapping["json_field"] if mapping else field
        if _requirement(field) != field_map.REQ_MUST or canonical in read:
            continue
        existing = next((row for row in header if row.get("mapping") and row["mapping"]["json_field"] == canonical), None)
        json_value = next((v for n in _names(field) for _, v in [json_values.get(compare._norm_key(n), (None, None))]
                           if not _empty(v)), "")
        if existing is not None:
            existing["side"] = PDF_UNCHECKED
            existing["comment"] = UNCHECKED_COMMENT
            continue
        rows.append({"field": field, "json_key": field if json_value != "" else "", "pdf": "", "json": str(json_value),
                     "match": None, "side": PDF_UNCHECKED, "comment": UNCHECKED_COMMENT, "mapping": mapping})
    return rows


def _is_hardware(sku) -> bool:
    return str(sku or "").strip().upper().startswith(_HARDWARE_PREFIXES)


def _header_values(data) -> dict:
    """Normalised header key -> (original key, value), read the way Compare reads the JSON header."""
    return {compare._norm_key(k): (k, v) for k, v in compare._json_header(data).items()}


def _line_value(obj: dict, field: str):
    return compare._pick(obj, _LINE_KEYS[field])


def check(data, slug: str) -> dict:
    """Coverage report for parsed JSON `data` and a distributor slug. Never raises on an unknown slug."""
    layout = layout_for(slug)
    if layout is None:
        return {"available": False, "reason": f"No layout coverage is defined for '{slug}'."}

    inferred = layout["status"] != STATUS_MAPPED
    header = _header_values(data)
    mapped = layout["header_fields"]
    # A field can go by two names (the agent's Total_Amount is the sheet's Total_Amount_Raw): either one counts.
    mapped_keys = {compare._norm_key(n) for f in mapped for n in _names(f)}

    missed = []
    filled = 0
    for field in mapped:
        value = next((v for n in _names(field) for _, v in [header.get(compare._norm_key(n), (None, None))]
                      if not _empty(v)), None)
        if not _empty(value):
            filled += 1
            continue
        requirement = _requirement(field)
        missed.append({
            "field": field,
            "requirement": requirement,
            "severity": SEV_MISSED if requirement == field_map.REQ_MUST else SEV_INFO,
            "comment": ("This layout maps the field but it is empty in the JSON."
                        if requirement == field_map.REQ_MUST else
                        "Optional field: empty is normal when the PO does not print it."),
        })

    unexpected = []
    if not inferred:
        # Only fields the JSON header actually carries can be compared; the envelope keys are not PO fields.
        for norm, (key, value) in header.items():
            if norm in mapped_keys or norm in compare.JSON_ENVELOPE_KEYS or _empty(value):
                continue
            if field_map.header_mapping(key) is None:
                continue  # not a PO field the engine knows, so nothing to say about it
            unexpected.append({
                "field": key,
                "value": str(value),
                "comment": "Filled, but this layout does not map the field. Check it is really printed on the PO.",
            })

    line_gaps = []
    json_lines = compare.load_json_lines(data)
    for index, obj in enumerate(json_lines, 1):
        sku = compare._pick(obj, "sku")
        for field in layout["line_fields"]:
            if not _empty(_line_value(obj, field)):
                continue
            if field == "Subscription_Term" and _is_hardware(sku):
                continue
            line_gaps.append({"line": index, "sku": str(sku or ""), "field": field,
                              "comment": f"{field} is empty on this line."})
    # A line field counts as filled when the JSON has lines and none of them has a gap for it.
    gapped = {gap["field"] for gap in line_gaps}
    line_filled = sum(1 for field in layout["line_fields"] if json_lines and field not in gapped)

    note = ""
    if inferred:
        note = ("This layout is INFERRED (built from notes and regexes, not marked up by the business): "
                "the list of expected fields is a draft, and 'unexpected' fields are not reported.")
    return {
        "available": True,
        "layout_id": layout["layout_id"],
        "layout_name": layout["name"],
        "status": layout["status"],
        # Expected = header fields + line-item fields, so the tiles add up: 21 header + 5 line = 26.
        "expected": len(mapped) + len(layout["line_fields"]),
        "filled": filled + line_filled,
        "header_expected": len(mapped),
        "header_filled": filled,
        "line_expected": len(layout["line_fields"]),
        "line_filled": line_filled,
        "missed": missed,
        "unexpected": unexpected,
        "line_gaps": line_gaps,
        "note": note,
    }
