"""Validates the `meta.completeness` block of a PO extraction agent result against the order it describes.

The agent publishes {purchase_order, meta, review, errors, ...}. meta.completeness says how many header and line
fields came back filled. This module recomputes those numbers from the purchase_order itself, with the same rules the
agent uses (po_extraction_agent/output.py: build_completeness), and reports every place the block disagrees with the
payload, plus run-level problems (failed LLM calls, bad checksum, line count) and, for a known layout, which empty
fields the layout actually maps.

Severity:
  error    the block or the run is wrong (counts do not add up, block disagrees with the payload, run failed)
  warning  the data is worth a look (a required field is empty although the layout maps it, a term is missing on a
           non-hardware line)
  info     expected or normal (an empty optional field, no term on a hardware line, an empty field the layout does
           not map)

An empty field is a fact, not necessarily an error: the PO may not print it. Only `error` findings make `ok` false.
"""

import json
import sys
from pathlib import Path

from . import field_map, layout_coverage

HEADER_FIELDS = (
    "Distributor_Name Bill_To_Name Po_Number Payment_Term Po_Date Customer_Requested_Ship_Date Account_Name "
    "End_User_Po_Number Quote_Number Partner_Name Ship_To_Name Ship_To_Contact_Name Ship_To_Email "
    "Ship_To_Phone_Number Shipping_Carrier Service_Level Shipping_Account_Number Shipping_Method "
    "Total_Excl_VAT_HST_GST VAT_HST_GST Total_Amount Currency Note_on_Contingency_and_Special_Language "
    "ShippingCountry ShippingState_Province ShippingPostalCode ShippingCity ShippingStreet"
).split()
LINE_FIELDS = ("Product_Name", "Quantity", "Unit_Price", "Subscription_Term", "Total_Price")
# The nine header fields the Stage PO does not count; the rest are the "required" header fields.
EXCLUDED_HEADER_FIELDS = frozenset({
    "Total_Excl_VAT_HST_GST", "VAT_HST_GST", "Partner_Name", "Note_on_Contingency_and_Special_Language",
    "Customer_Requested_Ship_Date", "Ship_To_Phone_Number", "Shipping_Carrier", "Service_Level",
    "Shipping_Account_Number",
})
REQUIRED_HEADER_FIELDS = tuple(f for f in HEADER_FIELDS if f not in EXCLUDED_HEADER_FIELDS)
# Every line counts these; Subscription_Term only when the line has one (hardware has none). Total_Price never.
COUNTED_LINE_FIELDS = ("Product_Name", "Quantity", "Unit_Price")

ERROR, WARNING, INFO = "error", "warning", "info"


def _empty(value) -> bool:
    return value is None or not str(value).strip()


def _split(result: dict) -> tuple[dict, list[dict], dict]:
    """(header, lines, meta) from an agent result. A bare purchase order (no envelope) is accepted too."""
    po = result.get("purchase_order") if isinstance(result.get("purchase_order"), dict) else result
    lines = [line for line in po.get("Line_Items") or [] if isinstance(line, dict)]
    header = {k: v for k, v in po.items() if k != "Line_Items"}
    return header, lines, result.get("meta") if isinstance(result.get("meta"), dict) else {}


def recompute(header: dict, lines: list[dict]) -> dict:
    """The completeness block the agent would publish for this header and these lines."""
    def block(names):
        empty = [n for n in names if _empty(header.get(n))]
        return {"total": len(names), "filled": len(names) - len(empty), "empty": len(empty), "empty_fields": empty}

    empty_by_field: dict[str, list] = {}
    for position, line in enumerate(lines, 1):
        for name in LINE_FIELDS:
            if _empty(line.get(name)):
                empty_by_field.setdefault(name, []).append(line.get("Index", position))
    total_fields = len(lines) * len(LINE_FIELDS)
    empty = sum(len(v) for v in empty_by_field.values())

    required = block(REQUIRED_HEADER_FIELDS)
    expected = required["total"]
    actual = expected - required["empty"]
    for line in lines:
        names = COUNTED_LINE_FIELDS + (("Subscription_Term",) if line.get("Subscription_Term") is not None else ())
        expected += len(names)
        actual += sum(not _empty(line.get(n)) for n in names)
    return {
        "header": block(HEADER_FIELDS),
        "required_header": required,
        "lines": {"line_items": len(lines), "total_fields": total_fields, "filled": total_fields - empty,
                  "empty": empty, "empty_by_field": empty_by_field},
        "ExpectedExtractedField": expected,
        "ActualExtractedField": actual,
    }


def extraction_fields(header: dict, lines: list[dict]) -> list[dict]:
    """Every field of the order with its value, so the completeness numbers can be read field by field.

    status: 'filled', 'missing' (expected but empty) or 'not_counted' (not expected: an optional header field).
    Header: the 19 required fields are expected. Lines: all five fields of every line are expected (lines x 5), which
    is meta.completeness.lines: total_fields / filled / empty. Expected = filled + missing; Actual = filled.

    stage_po marks the fields the Stage PO's own count (ExpectedExtractedField / ActualExtractedField) includes. It is
    narrower than the line rule above: it leaves out Total_Price, and a term that is null."""
    def row(scope, line, sku, field, value, expected, stage_po, reason=""):
        empty = _empty(value)
        return {"scope": scope, "line": line, "sku": sku, "field": field, "value": "" if empty else str(value),
                "status": ("missing" if empty else "filled") if expected else "not_counted",
                "stage_po": stage_po, "reason": reason}

    rows = [row("header", None, "", name, header.get(name), name in REQUIRED_HEADER_FIELDS, name in REQUIRED_HEADER_FIELDS,
                "" if name in REQUIRED_HEADER_FIELDS else "Optional header field: not counted") for name in HEADER_FIELDS]
    for position, line in enumerate(lines, 1):
        index, sku = line.get("Index", position), str(line.get("Product_Name") or "")
        for name in LINE_FIELDS:
            value = line.get(name)
            stage_po = name in COUNTED_LINE_FIELDS or (name == "Subscription_Term" and value is not None)
            reason = ""
            if _empty(value) and name == "Subscription_Term":
                reason = ("Hardware line: no term is normal" if layout_coverage._is_hardware(sku)
                          else "No subscription term on this line")
            elif not stage_po:
                reason = "Counted here; the Stage PO count leaves out Total_Price"
            rows.append(row("line", index, sku, name, value, True, stage_po, reason))
    return rows


def header_checklist(header: dict) -> list[dict]:
    """Every header field of the mapping sheet, in the sheet's order, with its value and whether it came back filled.

    Unlike extraction_fields this is not tied to the counting rules: all 28 fields are listed, each with its Stage PO
    field(s), type and Must / Optional / Not required. The sheet calls the total Total_Amount_Raw and the agent's JSON
    calls it Total_Amount; either spelling fills it."""
    rows = []
    for number, (name, stage_fields, type_, requirement, note) in enumerate(field_map.HEADER_MAP, 1):
        value = header.get(name)
        if _empty(value) and name == "Total_Amount_Raw":
            value = header.get("Total_Amount")
        rows.append({"number": number, "field": name, "stage_fields": list(stage_fields), "type": type_,
                     "requirement": requirement, "note": note, "value": "" if _empty(value) else str(value),
                     "status": "empty" if _empty(value) else "filled"})
    return rows


def page_rows(meta: dict) -> list[dict]:
    """meta.pages as table rows. `final` is the SKU count the model ended with on the page: the count after a retry
    when the retry was kept, else the first answer. A page whose final count differs from the anchor count (the SKUs
    found by pattern on the page) is flagged `count_differs`; a retried page whose count now agrees is `retried`."""
    rows = []
    for page in meta.get("pages") if isinstance(meta.get("pages"), list) else []:
        if not isinstance(page, dict):
            continue
        anchor, model, after = page.get("anchor_sku_count"), page.get("model_sku_count"), page.get("model_sku_count_after_retry")
        final = after if page.get("retry_kept") and after is not None else model
        status = "count_differs" if anchor != final else ("retried" if page.get("retried") else "ok")
        rows.append({"page": page.get("page"), "anchor": anchor, "model": model, "retried": bool(page.get("retried")),
                     "retry_stage": page.get("retry_stage"), "retry_reasons": page.get("retry_reasons") or [],
                     "after_retry": after, "retry_kept": page.get("retry_kept"), "final": final, "status": status})
    return rows


def run_details(result: dict, meta: dict, lines: list[dict]) -> dict:
    """The run behind the result: ids, distributor, page and line counts, checksum, LLM usage, retries, SKU fixes."""
    review = [item for item in result.get("review") or [] if isinstance(item, dict)]
    return {
        "correlation_id": result.get("correlation_id"), "trace_id": result.get("trace_id"), "status": result.get("status"),
        "distributor": meta.get("distributor"), "distributor_version": meta.get("distributor_version"),
        "prompt_version": meta.get("prompt_version"),
        "page_count": meta.get("page_count"), "line_item_count": meta.get("line_item_count"), "lines_in_order": len(lines),
        "checksum": {"ok": meta.get("checksum_ok"), "line_sum": meta.get("checksum_line_sum"),
                     "expected": meta.get("checksum_expected"), "basis": meta.get("checksum_basis")},
        "llm": {"model": meta.get("llm_model"), "calls": meta.get("llm_calls"), "failures": meta.get("llm_failures"),
                "input_tokens": meta.get("input_tokens"), "output_tokens": meta.get("output_tokens"),
                "latency_s": meta.get("latency_s")},
        "retried_pages": meta.get("retried_pages") if isinstance(meta.get("retried_pages"), list) else [],
        "sku_fixes": [fix for fix in meta.get("sku_fixes") or [] if isinstance(fix, dict)],
        "errors": result.get("errors") or [],
        "review": review,
    }


def _layout_for(distributor_id) -> dict | None:
    return layout_coverage._data()["layouts"].get(distributor_id) if distributor_id else None


class _Report:
    def __init__(self):
        self.findings: list[dict] = []
        self.checks = 0

    def check(self, passed: bool, name: str, detail: str, severity: str = ERROR) -> bool:
        """Records one check; a failed one becomes a finding with the given severity."""
        self.checks += 1
        if not passed:
            self.findings.append({"severity": severity, "check": name, "detail": detail})
        return passed

    def note(self, severity: str, name: str, detail: str) -> None:
        self.findings.append({"severity": severity, "check": name, "detail": detail})


def _diff_blocks(report: _Report, claimed: dict, actual: dict) -> None:
    """Block against recomputation, one check per number or list, so the finding names what is off."""
    for part in ("header", "required_header"):
        c, a = claimed.get(part) or {}, actual[part]
        report.check(c.get("total") == a["total"], f"{part}.total", f"block says {c.get('total')}, expected {a['total']}")
        report.check(c.get("filled") == a["filled"], f"{part}.filled",
                     f"block says {c.get('filled')}, payload has {a['filled']} filled")
        report.check(c.get("empty") == a["empty"], f"{part}.empty", f"block says {c.get('empty')}, payload has {a['empty']} empty")
        report.check(c.get("empty_fields") == a["empty_fields"], f"{part}.empty_fields",
                     f"block lists {c.get('empty_fields')}, payload has {a['empty_fields']}")
    c, a = claimed.get("lines") or {}, actual["lines"]
    for key in ("line_items", "total_fields", "filled", "empty"):
        report.check(c.get(key) == a[key], f"lines.{key}", f"block says {c.get(key)}, payload gives {a[key]}")
    report.check(c.get("empty_by_field") == a["empty_by_field"], "lines.empty_by_field",
                 f"block lists {c.get('empty_by_field')}, payload has {a['empty_by_field']}")
    for key in ("ExpectedExtractedField", "ActualExtractedField"):
        report.check(claimed.get(key) == actual[key], key, f"block says {claimed.get(key)}, payload gives {actual[key]}")


def _internal_consistency(report: _Report, claimed: dict) -> None:
    """The block's own arithmetic, independent of the payload."""
    for part in ("header", "required_header"):
        b = claimed.get(part) or {}
        report.check(b.get("filled", 0) + b.get("empty", 0) == b.get("total"), f"{part}.sum",
                     f"filled {b.get('filled')} + empty {b.get('empty')} != total {b.get('total')}")
        report.check(len(b.get("empty_fields") or []) == b.get("empty"), f"{part}.empty_fields_length",
                     f"{len(b.get('empty_fields') or [])} names listed, empty says {b.get('empty')}")
    lines = claimed.get("lines") or {}
    report.check(lines.get("filled", 0) + lines.get("empty", 0) == lines.get("total_fields"), "lines.sum",
                 f"filled {lines.get('filled')} + empty {lines.get('empty')} != total_fields {lines.get('total_fields')}")
    report.check(sum(len(v) for v in (lines.get("empty_by_field") or {}).values()) == lines.get("empty"),
                 "lines.empty_by_field_sum", "empty_by_field entries do not add up to empty")
    header_empty = set((claimed.get("header") or {}).get("empty_fields") or [])
    required_empty = set((claimed.get("required_header") or {}).get("empty_fields") or [])
    report.check(required_empty <= header_empty, "required_subset_of_header",
                 f"required empty fields missing from the header list: {sorted(required_empty - header_empty)}")


def _run_checks(report: _Report, result: dict, meta: dict, lines: list[dict]) -> None:
    report.check(result.get("status", "success") == "success", "status", f"status is {result.get('status')!r}")
    report.check(not result.get("errors"), "errors", f"the run reported errors: {result.get('errors')}")
    report.check(not meta.get("llm_failures"), "llm_failures", f"{meta.get('llm_failures')} LLM call(s) failed")
    if "line_item_count" in meta:
        report.check(meta["line_item_count"] == len(lines), "meta.line_item_count",
                     f"meta says {meta['line_item_count']} lines, the order has {len(lines)}")
    if "checksum_ok" in meta:
        report.check(meta["checksum_ok"] is True, "meta.checksum_ok",
                     f"line total {meta.get('checksum_line_sum')} does not match {meta.get('checksum_expected')} "
                     f"({meta.get('checksum_basis')})")
    indexes = [line.get("Index") for line in lines]
    report.check(indexes == list(range(1, len(lines) + 1)), "line_index_sequence",
                 f"line Index values are {indexes}, expected 1..{len(lines)}", WARNING)
    if (review := result.get("review")):
        report.note(WARNING, "review", f"{len(review)} item(s) flagged for review: "
                    f"{sorted({str(item.get('type')) for item in review if isinstance(item, dict)})}")
    pages = page_rows(meta)
    # The agent keeps retried_pages and the per-page flags in step; a result where they differ was altered or truncated.
    flagged = sorted(p["page"] for p in pages if p["retried"])
    if isinstance(meta.get("retried_pages"), list) and pages:
        report.check(flagged == sorted(meta["retried_pages"]), "meta.retried_pages",
                     f"retried_pages is {meta['retried_pages']}, the pages marked retried are {flagged}", WARNING)
    # meta.pages does not always list every page of the document (it did not in about half of the real results), so a
    # shorter list is information, not a failure.
    if "page_count" in meta and pages and len(pages) != meta["page_count"]:
        report.note(INFO, "meta.pages", f"meta.pages lists {len(pages)} page(s); page_count is {meta['page_count']}.")
    for p in pages:
        if p["status"] == "count_differs":
            kept = {True: "kept", False: "not kept"}.get(p["retry_kept"], "no retry")
            report.note(WARNING, f"page_count:{p['page']}", f"Page {p['page']}: {p['anchor']} SKU(s) found on the page, the model "
                        f"returned {p['final']} (retry: {kept}). Some lines on this page may be missing or extra.")
        elif p["status"] == "retried":
            report.note(INFO, f"page_retried:{p['page']}", f"Page {p['page']} was retried ({p['retry_stage']}) and now agrees: {p['final']} SKU(s).")
    for fix in meta.get("sku_fixes") or []:
        if isinstance(fix, dict):
            report.note(INFO, "sku_fix", f"Line {fix.get('index')}: SKU corrected from {fix.get('original')!r} to {fix.get('corrected')!r}.")


def _data_findings(report: _Report, header: dict, lines: list[dict], layout: dict | None, actual: dict) -> None:
    """What the empty fields mean for this layout. Empty is only worth a warning where the layout maps the field."""
    mapped = set(layout["header_fields"]) if layout else None
    for name in actual["required_header"]["empty_fields"]:
        if mapped is None:
            report.note(WARNING, f"required_empty:{name}", f"Required header field {name} is empty (no layout known to say if the PO prints it).")
        elif name in mapped:
            report.note(WARNING, f"required_empty:{name}", f"Required header field {name} is empty but this layout maps it: likely an extraction miss.")
        else:
            report.note(INFO, f"required_empty:{name}", f"Required header field {name} is empty; this layout does not map it, so empty is expected.")
    for name in actual["header"]["empty_fields"]:
        if name not in actual["required_header"]["empty_fields"]:
            report.note(INFO, f"optional_empty:{name}", f"Optional header field {name} is empty.")
    for position, line in enumerate(lines, 1):
        for name in LINE_FIELDS:
            if not _empty(line.get(name)):
                continue
            sku = str(line.get("Product_Name") or "")
            if name == "Subscription_Term" and layout_coverage._is_hardware(sku):
                report.note(INFO, "line_term", f"Line {line.get('Index', position)} ({sku}): hardware has no term.")
            elif name == "Total_Price":
                report.note(INFO, "line_total", f"Line {line.get('Index', position)} ({sku}): Total_Price is empty (not counted).")
            else:
                report.note(WARNING, f"line_empty:{name}", f"Line {line.get('Index', position)} ({sku or 'no SKU'}): {name} is empty.")


def validate(result) -> dict:
    """Full validation report for one agent result (parsed JSON). Never raises on a malformed result."""
    report = _Report()
    if not isinstance(result, dict):
        return {"ok": False, "distributor": None, "summary": {"checks": 1, "errors": 1, "warnings": 0, "info": 0},
                "findings": [{"severity": ERROR, "check": "shape", "detail": "The JSON is not an object."}],
                "recomputed": None, "claimed": None, "fields": [], "header_checklist": [], "run": None, "pages": []}
    header, lines, meta = _split(result)
    actual = recompute(header, lines)
    claimed = meta.get("completeness")

    if not isinstance(claimed, dict):
        report.check(False, "meta.completeness", "The result has no meta.completeness block to validate.")
    else:
        _internal_consistency(report, claimed)
        _diff_blocks(report, claimed, actual)

    distributor = meta.get("distributor")
    layout = _layout_for(distributor)
    if distributor and layout is None:
        report.note(INFO, "layout", f"No layout coverage is defined for {distributor!r}, so empty fields are not judged against a layout.")
    _run_checks(report, result, meta, lines)
    _data_findings(report, header, lines, layout, actual)

    count = lambda severity: sum(1 for f in report.findings if f["severity"] == severity)
    return {
        "ok": count(ERROR) == 0,
        "distributor": distributor,
        "layout": layout["name"] if layout else None,
        # expected / actual are the Stage PO's own count (ExpectedExtractedField / ActualExtractedField), the numbers the
        # agent publishes. fields_expected / fields_actual count every field the page lists: the 19 required header
        # fields plus all five fields of every line.
        "summary": {"checks": report.checks, "errors": count(ERROR), "warnings": count(WARNING), "info": count(INFO),
                    "expected": actual["ExpectedExtractedField"], "actual": actual["ActualExtractedField"],
                    "fields_expected": actual["required_header"]["total"] + actual["lines"]["total_fields"],
                    "fields_actual": actual["required_header"]["filled"] + actual["lines"]["filled"]},
        "findings": sorted(report.findings, key=lambda f: (ERROR, WARNING, INFO).index(f["severity"])),
        "recomputed": actual,
        "claimed": claimed,
        "fields": extraction_fields(header, lines),
        "header_checklist": header_checklist(header),
        "run": run_details(result, meta, lines),
        "pages": page_rows(meta),
    }


def is_agent_result(data) -> bool:
    """True for something shaped like an agent result (has a purchase_order or a meta), as opposed to other JSON."""
    return isinstance(data, dict) and ("purchase_order" in data or "meta" in data)


def validate_text(text: str) -> dict:
    return validate(json.loads(text))


def main(argv: list[str]) -> int:
    """python -m pdf_engine.completeness <file-or-folder>...  : one line per result, details for the failures."""
    files: list[Path] = []
    for arg in argv:
        path = Path(arg)
        files.extend(sorted(path.rglob("*.json")) if path.is_dir() else [path])
    if not files:
        print("usage: python -m pdf_engine.completeness <json-file-or-folder>...")
        return 2
    failed = skipped = 0
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"ERROR {path}: {exc}")
            failed += 1
            continue
        if not is_agent_result(data):
            skipped += 1  # a folder holds other JSON too; only a file that looks like an agent result is judged
            continue
        report = validate(data)
        s = report["summary"]
        print(f"{'OK   ' if report['ok'] else 'FAIL '} {path.name}  [{report['distributor']}]  "
              f"errors={s['errors']} warnings={s['warnings']} expected={s.get('expected')} actual={s.get('actual')}")
        if not report["ok"]:
            failed += 1
        for finding in report["findings"]:
            if finding["severity"] != INFO:
                print(f"      {finding['severity']:7} {finding['check']}: {finding['detail']}")
    judged = len(files) - skipped
    print(f"\n{judged - failed}/{judged} passed" + (f" ({skipped} non-agent JSON skipped)" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
