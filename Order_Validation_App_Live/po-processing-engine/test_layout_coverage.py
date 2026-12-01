"""Tests for the per-distributor layout coverage check (pdf_engine/layout_coverage.py).

Run from this folder:  python -m pytest test_layout_coverage.py -q
"""

import copy
import json

import pytest

import distributors
from pdf_engine import layout_coverage as lc

ADN = "ADN Distribution GmbH"
COMPUTER_GROSS = "Computer Gross spa"
INGRAM = "Ingram Micro Canada"
INFERRED_SLUG = "pt-ecs-indo-jaya"  # ecs/indonesia: an INFERRED layout

HEADER_FIELDS = (
    "Distributor_Name Bill_To_Name Po_Number Payment_Term Po_Date Customer_Requested_Ship_Date Account_Name End_User_Po_Number "
    "Quote_Number Partner_Name Ship_To_Name Ship_To_Contact_Name Ship_To_Email Ship_To_Phone_Number Shipping_Carrier Service_Level "
    "Shipping_Account_Number Shipping_Method Total_Excl_VAT_HST_GST VAT_HST_GST Total_Amount Currency "
    "Note_on_Contingency_and_Special_Language ShippingCountry ShippingState_Province ShippingPostalCode ShippingCity ShippingStreet"
).split()
LINE_FIELDS = {"Product_Name", "Quantity", "Unit_Price", "Subscription_Term", "Total_Price"}


def _po(slug: str, **overrides) -> dict:
    """A purchase order in the agent's result shape with every field this layout maps filled in."""
    layout = lc.layout_for(slug)
    po = {field: f"value-{field}" for field in layout["header_fields"]}
    po["Line_Items"] = [
        {"Index": 1, "Product_Name": "RS-BT-FE-PE-PP", "Quantity": "10", "Unit_Price": "10.00", "Subscription_Term": 12, "Total_Price": "100.00"},
        {"Index": 2, "Product_Name": "RS-BT-EDG-PE-PP", "Quantity": "5", "Unit_Price": "2.00", "Subscription_Term": 36, "Total_Price": "10.00"},
    ]
    po.update(overrides)
    return {"correlation_id": "c1", "status": "success", "purchase_order": po, "trace_id": "t1"}


def _missed(report: dict) -> dict:
    return {row["field"]: row for row in report["missed"]}


# ---- the data file -------------------------------------------------------------------

def test_data_file_has_every_layout_and_slug():
    data = json.loads(lc.DATA_PATH.read_text(encoding="utf-8"))
    assert len(data["layouts"]) == 23
    assert sum(1 for v in data["layouts"].values() if v["status"] == "MAPPED") == 10
    assert len(data["slug_to_layout"]) == 24


def test_every_app_distributor_resolves_to_a_layout():
    # The app's own registry is the source of truth for slugs, so a new distributor added there fails here
    # until it is given a layout.
    slugs = {d.slug for d in distributors.REGISTRY}
    mapped = set(json.loads(lc.DATA_PATH.read_text(encoding="utf-8"))["slug_to_layout"])
    assert slugs == mapped, f"unmapped: {sorted(slugs - mapped)}; stale: {sorted(mapped - slugs)}"
    for slug in slugs:
        assert lc.layout_for(slug) is not None


def test_every_field_name_in_the_data_is_a_real_field():
    # A typo here would silently switch a check off, so the names are pinned to the published schema.
    data = json.loads(lc.DATA_PATH.read_text(encoding="utf-8"))
    for layout_id, layout in data["layouts"].items():
        assert set(layout["header_fields"]) <= set(HEADER_FIELDS), layout_id
        assert set(layout["line_fields"]) <= LINE_FIELDS, layout_id
        assert layout["status"] in ("MAPPED", "INFERRED"), layout_id


# ---- header: missed ------------------------------------------------------------------

def test_complete_json_has_nothing_missed():
    report = lc.check(_po(ADN), ADN)
    assert report["available"] is True
    assert report["layout_id"] == "adn/germany"
    assert report["status"] == "MAPPED"
    assert report["missed"] == [] and report["line_gaps"] == []
    assert report["filled"] == report["expected"] == 23 + 5  # 23 header + 5 line-item fields


def test_empty_must_field_is_reported_as_missed():
    report = lc.check(_po(ADN, Quote_Number=""), ADN)
    row = _missed(report)["Quote_Number"]
    assert row["severity"] == lc.SEV_MISSED and row["requirement"] == "Must"
    assert report["filled"] == report["expected"] - 1
    assert report["header_filled"] == report["header_expected"] - 1


def test_absent_field_counts_the_same_as_an_empty_one():
    po = _po(ADN)
    del po["purchase_order"]["Quote_Number"]
    assert "Quote_Number" in _missed(lc.check(po, ADN))


def test_whitespace_only_value_is_empty():
    assert "Quote_Number" in _missed(lc.check(_po(ADN, Quote_Number="   "), ADN))


def test_empty_optional_field_is_information_not_an_error():
    # Computer Gross maps Customer_Requested_Ship_Date, which is Optional: blank on most valid POs.
    report = lc.check(_po(COMPUTER_GROSS, Customer_Requested_Ship_Date=""), COMPUTER_GROSS)
    row = _missed(report)["Customer_Requested_Ship_Date"]
    assert row["severity"] == lc.SEV_INFO and row["requirement"] == "Optional"


def test_total_amount_uses_the_must_rule_despite_the_raw_name_in_the_sheet():
    # The mapping sheet calls it Total_Amount_Raw; the agent's JSON calls it Total_Amount.
    assert _missed(lc.check(_po(ADN, Total_Amount=""), ADN))["Total_Amount"]["severity"] == lc.SEV_MISSED


def test_key_spelling_does_not_matter():
    po = _po(ADN)
    body = po["purchase_order"]
    body["PoNumber"] = body.pop("Po_Number")  # a different spelling of the same key
    assert "Po_Number" not in _missed(lc.check(po, ADN))


def test_flat_json_without_a_purchase_order_wrapper_works():
    flat = _po(ADN)["purchase_order"]
    assert lc.check(flat, ADN)["missed"] == []


# ---- header: unexpected --------------------------------------------------------------

def test_filled_field_the_layout_does_not_map_is_unexpected_for_a_mapped_layout():
    report = lc.check(_po(ADN, Service_Level="Express"), ADN)
    assert [u["field"] for u in report["unexpected"]] == ["Service_Level"]


def test_unexpected_is_never_reported_for_an_inferred_layout():
    report = lc.check(_po(INFERRED_SLUG, Service_Level="Express", Shipping_Carrier="DHL"), INFERRED_SLUG)
    assert report["status"] == "INFERRED"
    assert report["unexpected"] == []
    assert "INFERRED" in report["note"]


def test_missed_is_still_reported_for_an_inferred_layout():
    assert "Quote_Number" in _missed(lc.check(_po(INFERRED_SLUG, Quote_Number=""), INFERRED_SLUG))


def test_envelope_keys_and_unknown_keys_are_not_unexpected_fields():
    po = _po(ADN)
    po["purchase_order"]["Some_Internal_Key"] = "x"
    report = lc.check(po, ADN)
    assert all(u["field"] not in ("correlation_id", "status", "trace_id", "Some_Internal_Key") for u in report["unexpected"])


# ---- lines ---------------------------------------------------------------------------

def test_empty_mapped_line_field_is_listed_with_its_line_and_sku():
    po = _po(ADN)
    po["purchase_order"]["Line_Items"][1]["Unit_Price"] = ""
    gaps = lc.check(po, ADN)["line_gaps"]
    assert gaps == [{"line": 2, "sku": "RS-BT-EDG-PE-PP", "field": "Unit_Price", "comment": "Unit_Price is empty on this line."}]


def test_null_term_on_a_software_line_is_a_gap():
    po = _po(ADN)
    po["purchase_order"]["Line_Items"][0]["Subscription_Term"] = None
    assert [(g["line"], g["field"]) for g in lc.check(po, ADN)["line_gaps"]] == [(1, "Subscription_Term")]


@pytest.mark.parametrize("sku", ["RH-7404-01", "RC-HW-CABLE", "rh-6304s-01"])
def test_null_term_on_a_hardware_line_is_not_a_gap(sku):
    po = _po(ADN)
    line = po["purchase_order"]["Line_Items"][0]
    line.update(Product_Name=sku, Subscription_Term=None)
    assert lc.check(po, ADN)["line_gaps"] == []


def test_a_line_field_the_layout_does_not_map_is_not_checked():
    # Carahsoft maps no Subscription_Term, so a missing term there is not a gap.
    assert "Subscription_Term" not in lc.layout_for("Carahsoft Technology Corp")["line_fields"]
    po = _po("Carahsoft Technology Corp")
    for line in po["purchase_order"]["Line_Items"]:
        line["Subscription_Term"] = None
    assert lc.check(po, "Carahsoft Technology Corp")["line_gaps"] == []


# ---- robustness ----------------------------------------------------------------------

def test_unknown_slug_is_reported_not_raised():
    report = lc.check(_po(ADN), "No Such Distributor")
    assert report["available"] is False and "No Such Distributor" in report["reason"]


@pytest.mark.parametrize("data", [{}, [], {"purchase_order": {}}, {"purchase_order": {"Line_Items": []}}])
def test_empty_or_odd_json_does_not_raise(data):
    report = lc.check(data, ADN)
    assert report["available"] is True
    assert len(report["missed"]) == report["header_expected"]  # no header field is filled
    assert report["filled"] == 0


def test_check_does_not_change_its_input():
    po = _po(ADN, Quote_Number="")
    before = copy.deepcopy(po)
    lc.check(po, ADN)
    assert po == before


@pytest.mark.parametrize("slug", sorted(json.loads(lc.DATA_PATH.read_text(encoding="utf-8"))["slug_to_layout"]))
def test_a_complete_json_is_clean_for_every_distributor(slug):
    report = lc.check(_po(slug), slug)
    assert report["available"] is True
    assert report["missed"] == [] and report["line_gaps"] == []


# ---- expected = header + line-item fields ----------------------------------------------

@pytest.mark.parametrize("slug", sorted(json.loads(lc.DATA_PATH.read_text(encoding="utf-8"))["slug_to_layout"]))
def test_expected_is_header_plus_line_item_fields_for_every_layout(slug):
    layout = lc.layout_for(slug)
    report = lc.check(_po(slug), slug)

    assert report["header_expected"] == len(layout["header_fields"])
    assert report["line_expected"] == len(layout["line_fields"])
    assert report["expected"] == report["header_expected"] + report["line_expected"]
    assert report["filled"] == report["header_filled"] + report["line_filled"]


def test_a_line_field_empty_on_any_line_is_not_counted_as_filled():
    po = _po(ADN)
    po["purchase_order"]["Line_Items"][0]["Unit_Price"] = ""

    report = lc.check(po, ADN)

    assert report["line_filled"] == report["line_expected"] - 1
    assert report["filled"] == report["expected"] - 1


def test_no_lines_means_no_line_field_is_filled():
    report = lc.check(_po(ADN, Line_Items=[]), ADN)

    assert report["line_filled"] == 0


# ---- Total_Amount and Total_Amount_Raw are one field -----------------------------------

def test_total_amount_raw_is_not_unexpected_when_the_layout_maps_total_amount():
    po = _po(INGRAM)
    po["purchase_order"].pop("Total_Amount", None)
    po["purchase_order"]["Total_Amount_Raw"] = "1624832.00"

    report = lc.check(po, INGRAM)

    assert "Total_Amount_Raw" not in [u["field"] for u in report["unexpected"]]
    assert "Total_Amount" not in _missed(report)  # the _Raw spelling fills it


# ---- Must fields the PDF could not check -------------------------------------------------

def _row(field, pdf="", json_value="", json_key=None):
    from pdf_engine import field_map
    return {"field": field, "json_key": json_key or "", "pdf": pdf, "json": json_value, "match": None,
            "mapping": field_map.header_mapping(field)}


def test_a_must_field_the_pdf_gave_no_value_for_is_listed_as_not_checked():
    # Po_Number was read from the PDF; every other Must field of this layout was not
    header = [dict(_row("Po_Number", "PO1", "PO1"), match=True)]

    rows = lc.pdf_unchecked_must_fields(header, _po(ADN), ADN)

    fields = {r["field"] for r in rows}
    assert "Distributor_Name" in fields and "Po_Number" not in fields
    assert all(r["side"] == lc.PDF_UNCHECKED and r["match"] is None for r in rows)
    assert all(r["mapping"]["requirement"] == "Must" for r in rows)


def test_an_optional_field_is_never_listed_as_not_checked():
    rows = lc.pdf_unchecked_must_fields([], _po(ADN), ADN)

    assert "Shipping_Carrier" not in {r["field"] for r in rows}  # Optional
    assert all(r["mapping"]["requirement"] == "Must" for r in rows)


def test_a_row_already_listed_as_only_in_json_is_relabelled_not_duplicated():
    header = [dict(_row("Distributor_Name", "", "ADN", json_key="Distributor_Name"), side="only_json")]

    rows = lc.pdf_unchecked_must_fields(header, _po(ADN), ADN)

    assert header[0]["side"] == lc.PDF_UNCHECKED
    assert "Distributor_Name" not in {r["field"] for r in rows}


def test_an_unknown_distributor_lists_nothing():
    assert lc.pdf_unchecked_must_fields([], _po(ADN), "No Such Distributor") == []
