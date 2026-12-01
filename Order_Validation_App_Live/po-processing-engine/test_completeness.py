"""Tests for the completeness validator (pdf_engine/completeness.py).

Run from this folder:  python -m pytest test_completeness.py -q
"""

import copy
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pdf_engine import completeness as cp

REAL_NOX = Path("/Users/Amara.Maheshkumar/Documents/EDI_Files/PO PDF_Agent/Bulk/NOX Co.,LTD./NOX20112026_46_agent_result.json")


def _result(distributor="nox/japan", terms=(36, 36, None), **header_overrides) -> dict:
    """A consistent agent result: the block is computed by recompute(), so it is right by construction."""
    header = {f: f"v-{f}" for f in cp.HEADER_FIELDS}
    header.update(Customer_Requested_Ship_Date="", Partner_Name="", Service_Level="", Shipping_Account_Number="",
                  Total_Excl_VAT_HST_GST="", VAT_HST_GST="", ShippingState_Province="")
    header.update(header_overrides)
    lines = [{"Index": i, "Product_Name": "RS-PF-RAC" if term else "RH-HW-1", "Quantity": "1", "Unit_Price": "10.00",
              "Subscription_Term": term, "Total_Price": "10.00"} for i, term in enumerate(terms, 1)]
    return {"correlation_id": "c", "status": "success", "purchase_order": {**header, "Line_Items": lines},
            "review": [], "errors": [],
            "meta": {"line_item_count": len(lines), "checksum_ok": True, "llm_failures": 0, "distributor": distributor,
                     "completeness": cp.recompute(header, lines)}, "trace_id": "t"}


def _failed(report: dict) -> set[str]:
    return {f["check"] for f in report["findings"] if f["severity"] == cp.ERROR}


def _finding(report: dict, check: str) -> dict:
    return next(f for f in report["findings"] if f["check"] == check)


def test_consistent_result_is_ok():
    report = cp.validate(_result())
    assert report["ok"] and report["summary"]["errors"] == 0


def test_counts_follow_the_agents_rules():
    # 19 required header fields; ShippingState_Province empty -> 18. Lines: 3 x (sku, qty, price) + 2 terms = 11.
    block = cp.recompute(*cp._split(_result())[:2])
    assert block["required_header"] == {"total": 19, "filled": 18, "empty": 1, "empty_fields": ["ShippingState_Province"]}
    assert block["header"]["total"] == 28 and block["header"]["empty"] == 7
    assert block["ExpectedExtractedField"] == 19 + 11 and block["ActualExtractedField"] == 18 + 11
    assert block["lines"]["empty_by_field"] == {"Subscription_Term": [3]}


def test_screenshot_numbers_reconcile():
    """The screenshot: 6 lines, terms empty on 3, 4, 5, one required header empty -> expected 40, actual 39."""
    result = _result(terms=(36, 36, None, None, None, 36))
    report = cp.validate(result)
    assert report["summary"]["expected"] == 19 + 6 * 3 + 3 == 40
    assert report["summary"]["actual"] == 39
    assert report["recomputed"]["lines"]["empty_by_field"] == {"Subscription_Term": [3, 4, 5]}
    assert report["ok"]


@pytest.mark.parametrize("path, value, check", [
    (("header", "filled"), 22, "header.filled"),
    (("header", "empty_fields"), ["Partner_Name"], "header.empty_fields"),
    (("required_header", "empty"), 0, "required_header.empty"),
    (("required_header", "empty_fields"), [], "required_header.empty_fields"),
    (("lines", "empty"), 9, "lines.empty"),
    (("lines", "empty_by_field"), {"Subscription_Term": [1]}, "lines.empty_by_field"),
    (("ExpectedExtractedField",), 99, "ExpectedExtractedField"),
    (("ActualExtractedField",), 99, "ActualExtractedField"),
])
def test_a_block_that_disagrees_with_the_payload_is_caught(path, value, check):
    result = _result()
    node = result["meta"]["completeness"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert check in _failed(cp.validate(result))


def test_arithmetic_inside_the_block_is_checked():
    result = _result()
    result["meta"]["completeness"]["lines"]["filled"] += 1
    assert "lines.sum" in _failed(cp.validate(result))


def test_required_empty_must_be_in_header_empty():
    result = _result()
    result["meta"]["completeness"]["header"]["empty_fields"].remove("ShippingState_Province")
    assert "required_subset_of_header" in _failed(cp.validate(result))


def test_missing_block_is_an_error():
    result = _result()
    del result["meta"]["completeness"]
    assert "meta.completeness" in _failed(cp.validate(result))


@pytest.mark.parametrize("mutate, check", [
    (lambda r: r["meta"].update(llm_failures=1), "llm_failures"),
    (lambda r: r["meta"].update(checksum_ok=False, checksum_line_sum=1, checksum_expected=2), "meta.checksum_ok"),
    (lambda r: r["meta"].update(line_item_count=7), "meta.line_item_count"),
    (lambda r: r.update(status="partial"), "status"),
    (lambda r: r.update(errors=["boom"]), "errors"),
])
def test_run_level_problems_are_errors(mutate, check):
    result = _result()
    mutate(result)
    assert check in _failed(cp.validate(result))


def test_empty_required_field_is_judged_against_the_layout():
    # NOX maps ShippingCity but not ShippingState_Province
    report = cp.validate(_result(ShippingCity=""))
    assert _finding(report, "required_empty:ShippingCity")["severity"] == cp.WARNING
    assert _finding(report, "required_empty:ShippingState_Province")["severity"] == cp.INFO
    assert report["ok"]  # an empty field is a fact, not an error


def test_unknown_layout_warns_rather_than_guessing():
    report = cp.validate(_result(distributor="nobody/nowhere"))
    assert _finding(report, "required_empty:ShippingState_Province")["severity"] == cp.WARNING
    assert _finding(report, "layout")["severity"] == cp.INFO


def test_missing_term_is_info_on_hardware_and_warning_otherwise():
    report = cp.validate(_result())  # line 3 is RH-HW-1 with no term
    assert _finding(report, "line_term")["severity"] == cp.INFO
    result = _result()
    result["purchase_order"]["Line_Items"][2]["Product_Name"] = "RS-PF-RAC"
    result["meta"]["completeness"] = cp.recompute(*cp._split(result)[:2])
    assert _finding(cp.validate(result), "line_empty:Subscription_Term")["severity"] == cp.WARNING


def test_malformed_input_never_raises():
    assert cp.validate([1, 2])["ok"] is False
    assert cp.validate({})["ok"] is False
    assert cp.validate({"purchase_order": {"Line_Items": "nope"}, "meta": "nope"})["ok"] is False


def test_bare_purchase_order_without_envelope_is_accepted():
    po = _result()["purchase_order"]
    assert cp.recompute(*cp._split(po)[:2])["required_header"]["total"] == 19


@pytest.mark.skipif(not REAL_NOX.exists(), reason="sample agent result not on this machine")
def test_real_nox_result_matches_the_agents_own_numbers():
    data = json.loads(REAL_NOX.read_text(encoding="utf-8"))
    report = cp.validate(data)
    assert report["ok"]
    assert report["recomputed"] == data["meta"]["completeness"]
    assert (report["summary"]["expected"], report["summary"]["actual"]) == (142, 141)
    # the header field that came back empty, and line 26's null term, which the line count treats as missing
    assert [(f["scope"], f["field"]) for f in report["fields"] if f["status"] == "missing"] == [
        ("header", "ShippingState_Province"), ("line", "Subscription_Term")]
    lines = [f for f in report["fields"] if f["scope"] == "line"]
    block = data["meta"]["completeness"]["lines"]
    assert (_expected(lines), _actual(lines)) == (block["total_fields"], block["filled"])


def _count(report: dict, status: str) -> int:
    return sum(1 for f in report["fields"] if f["status"] == status)


def _expected(rows) -> int:
    return sum(f["status"] in ("filled", "missing") for f in rows)


def _actual(rows) -> int:
    return sum(f["status"] == "filled" for f in rows)


def test_every_line_expects_all_five_fields():
    """Line items: lines x 5 fields (Product_Name, Quantity, Unit_Price, Subscription_Term, Total_Price)."""
    for terms in ((36, 36, None), (36, 36, None, None, None, 36), (None,)):
        report = cp.validate(_result(terms=terms))
        lines = [f for f in report["fields"] if f["scope"] == "line"]
        assert _expected(lines) == len(terms) * 5
        assert {f["field"] for f in lines} == set(cp.LINE_FIELDS)
        # the same numbers the agent publishes under meta.completeness.lines
        block = report["claimed"]["lines"]
        assert (_expected(lines), _actual(lines)) == (block["total_fields"], block["filled"])
        assert _expected(lines) - _actual(lines) == block["empty"]


def test_field_list_names_what_is_missing_and_what_is_not_counted():
    report = cp.validate(_result(terms=(36, 36, None)))
    by = {(f["scope"], f["line"], f["field"]): f for f in report["fields"]}
    assert by[("header", None, "ShippingState_Province")]["status"] == "missing"
    assert by[("header", None, "Partner_Name")]["status"] == "not_counted"       # optional header field
    assert by[("header", None, "Po_Number")]["status"] == "filled"
    assert by[("line", 1, "Total_Price")]["status"] == "filled"                   # Total_Price is a counted line field
    assert by[("line", 1, "Subscription_Term")]["status"] == "filled"
    assert by[("line", 3, "Subscription_Term")]["status"] == "missing"            # hardware line: no term
    assert "Hardware" in by[("line", 3, "Subscription_Term")]["reason"]
    assert by[("line", 1, "Unit_Price")]["status"] == "filled"


def test_stage_po_flag_matches_the_agents_narrower_count():
    """stage_po marks the fields behind ExpectedExtractedField / ActualExtractedField: no Total_Price, no null term."""
    for terms in ((36, 36, None), (36, 36, None, None, None, 36)):
        report = cp.validate(_result(terms=terms))
        staged = [f for f in report["fields"] if f["stage_po"]]
        assert _expected(staged) == report["summary"]["expected"]
        assert _actual(staged) == report["summary"]["actual"]
        assert not any(f["field"] == "Total_Price" for f in staged)


def test_an_empty_line_field_is_missing_and_lowers_both_counts():
    result = _result(terms=(36, 36))
    result["purchase_order"]["Line_Items"][1]["Unit_Price"] = ""
    result["meta"]["completeness"] = cp.recompute(*cp._split(result)[:2])
    report = cp.validate(result)
    assert next(f for f in report["fields"] if f["line"] == 2 and f["field"] == "Unit_Price")["status"] == "missing"
    assert report["summary"]["actual"] == report["summary"]["expected"] - 2        # the empty price and the empty state
    assert report["summary"]["fields_actual"] == report["summary"]["fields_expected"] - 2


def test_header_and_line_sections_add_up_to_the_totals():
    """The page shows header and lines separately; their Expected and Actual must sum to the overall field counts."""
    report = cp.validate(_result(terms=(36, 36, None, None, None, 36)))
    header = [f for f in report["fields"] if f["scope"] == "header"]
    lines = [f for f in report["fields"] if f["scope"] == "line"]
    assert (_expected(header), _actual(header)) == (19, 18)
    assert (_expected(lines), _actual(lines)) == (6 * 5, 6 * 5 - 3)                # 30 line fields, 3 empty terms
    assert _expected(header) + _expected(lines) == report["summary"]["fields_expected"] == 49
    assert _actual(header) + _actual(lines) == report["summary"]["fields_actual"] == 45
    assert (report["summary"]["expected"], report["summary"]["actual"]) == (40, 39)   # the Stage PO's own, unchanged
    assert {f["line"] for f in lines} == {1, 2, 3, 4, 5, 6}
    assert all(f["line"] is None for f in header)


def test_31_lines_expect_155_line_fields():
    """The Ingram sample: 31 lines x 5 fields = 155, of which 3 terms are empty."""
    terms = [None if i in (6, 15, 26) else 36 for i in range(1, 32)]
    report = cp.validate(_result(terms=terms))
    lines = [f for f in report["fields"] if f["scope"] == "line"]
    assert (_expected(lines), _actual(lines)) == (155, 152)


def test_field_list_is_present_for_malformed_input():
    assert cp.validate([1])["fields"] == []


def test_page_and_its_assets_are_served():
    import main
    client = TestClient(main.app)
    page = client.get("/completeness")
    assert page.status_code == 200 and "Validate Completeness" in page.text
    for asset in ("/static/completeness.js", "/static/completeness.css"):
        assert client.get(asset).status_code == 200
    # every id the script looks up exists in the page
    import re
    script = client.get("/static/completeness.js").text
    ids = set(re.findall(r'getElementById\("([^"]+)"\)', script))
    assert ids  # the pattern still finds the script's lookups
    ids |= set(re.findall(r'renderStats\("([^"]+)"', script))
    missing = {i for i in ids if f'id="{i}"' not in page.text}
    assert not missing, missing
    assert 'href="/completeness"' in client.get("/").text


def test_clear_button_sits_before_validate_and_clears_only_real_elements():
    import main, re
    client = TestClient(main.app)
    page = client.get("/completeness").text
    assert page.index('id="cpl-clear"') < page.index('id="cpl-run"')                # Clear comes first
    script = client.get("/static/completeness.js").text
    body = script[script.index("function clearAll()"):script.index("function renderFiles()")]
    cleared = set(re.findall(r'"(cpl-[a-z-]+)"', body))
    assert {"cpl-files", "cpl-results", "cpl-detail", "cpl-lines-body", "cpl-block-body"} <= cleared
    missing = {i for i in cleared if f'id="{i}"' not in page}
    assert not missing, missing                                                      # every id Clear touches exists
    # every table body on the page is emptied by Clear
    bodies = set(re.findall(r'<tbody id="(cpl-[a-z-]+)"', page))
    assert bodies <= cleared, bodies - cleared


def test_sections_are_in_the_requested_order():
    """Run details, Header fields, Line items, Review items, Pages, then Findings and the block comparison."""
    import main
    page = TestClient(main.app).get("/completeness").text
    order = ["cpl-run-body", "cpl-header-body", "cpl-checklist-body", "cpl-lines-body", "cpl-review-body",
             "cpl-pages-body", "cpl-findings-body", "cpl-block-body"]
    positions = [page.index(f'id="{table}"') for table in order]
    assert positions == sorted(positions), dict(zip(order, positions))
    titles = ["Run details", "Header fields", "Header field checklist", "Line items", "Review items", "Pages", "Findings", "Block in the file"]
    where = [page.index(f'class="card-title">{title}') for title in titles]
    assert where == sorted(where), dict(zip(titles, where))


REQUESTED_HEADER_ORDER = (
    "Distributor_Name Bill_To_Name Po_Number Payment_Term Po_Date Customer_Requested_Ship_Date Account_Name "
    "End_User_Po_Number Quote_Number Partner_Name Ship_To_Name Ship_To_Contact_Name Ship_To_Email "
    "Ship_To_Phone_Number Shipping_Carrier Service_Level Shipping_Account_Number Shipping_Method "
    "Total_Excl_VAT_HST_GST VAT_HST_GST Total_Amount_Raw Currency Note_on_Contingency_and_Special_Language "
    "ShippingCity ShippingState_Province ShippingPostalCode ShippingCountry ShippingStreet").split()


def test_header_checklist_lists_every_requested_field_in_order():
    rows = cp.validate(_result())["header_checklist"]
    assert [r["field"] for r in rows] == REQUESTED_HEADER_ORDER and len(rows) == 28
    by = {r["field"]: r for r in rows}
    assert by["ShippingState_Province"]["stage_fields"] == ["ShippingState__c", "ShippingStateCode__c"]
    assert by["ShippingState_Province"]["status"] == "empty" and by["Po_Number"]["status"] == "filled"
    assert by["Partner_Name"]["requirement"] == "Optional" and by["VAT_HST_GST"]["requirement"] == "Not required"


def test_header_checklist_total_amount_under_either_name():
    # the agent's JSON says Total_Amount; the sheet says Total_Amount_Raw
    by = {r["field"]: r for r in cp.validate(_result(Total_Amount="1,000.00"))["header_checklist"]}
    assert by["Total_Amount_Raw"]["value"] == "1,000.00" and by["Total_Amount_Raw"]["status"] == "filled"
    result = _result(Total_Amount="")
    result["purchase_order"]["Total_Amount_Raw"] = "2,000.00"
    by = {r["field"]: r for r in cp.validate(result)["header_checklist"]}
    assert by["Total_Amount_Raw"]["value"] == "2,000.00"
    by = {r["field"]: r for r in cp.validate(_result(Total_Amount=""))["header_checklist"]}
    assert by["Total_Amount_Raw"]["status"] == "empty"


def test_header_checklist_does_not_change_the_counts():
    report = cp.validate(_result())
    assert report["ok"] and report["summary"]["expected"] == 30 and report["summary"]["actual"] == 29


def test_endpoint():
    import main
    client = TestClient(main.app)
    files = {"json_file": ("r.json", io.BytesIO(json.dumps(_result()).encode()), "application/json")}
    response = client.post("/api/validate-completeness", files=files)
    assert response.status_code == 200 and response.json()["ok"] is True
    bad = copy.deepcopy(_result())
    bad["meta"]["completeness"]["ActualExtractedField"] = 0
    response = client.post("/api/validate-completeness", files={"json_file": ("r.json", json.dumps(bad).encode())})
    assert response.json()["ok"] is False
    assert client.post("/api/validate-completeness", files={"json_file": ("r.json", b"{nope")}).status_code == 400
    assert client.post("/api/validate-completeness", files={"json_file": ("r.json", b"")}).status_code == 400
