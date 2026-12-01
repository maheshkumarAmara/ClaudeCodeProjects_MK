"""Tests for the sheet-named header fields Compare derives from each parser's output (pdf_engine/compare_fields.py).

Each expected value is what the distributor's annotated mock-up says the field holds (the "How the agent reads it"
column), checked against the sample PO stored under data/templates/.

Run from this folder:  python -m pytest test_compare_fields.py -q
"""

import io
from pathlib import Path
import json

import pdfplumber
import pytest
from fastapi.testclient import TestClient

import main
from pdf_engine import compare, compare_fields, extractor


def _read(fields: dict) -> dict:
    """{sheet field: value} as Compare sees it: a value counts under the sheet field its key maps to."""
    out = {}
    for key, value in fields.items():
        mapping = compare.field_map.header_mapping(key, *compare.HEADER_ALIASES.get(key, ()))
        if mapping and value not in (None, "") and mapping["json_field"] not in out:
            out[mapping["json_field"]] = value
    return out


def _derived(slug: str) -> dict:
    path = extractor.find_template_path(slug)
    parsed = extractor.parse_pdf(slug, path, visible_only=True)
    with pdfplumber.open(path) as pdf:
        text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    return compare_fields.extend(slug, parsed, text)["fields"]


# ---- the rules the annotated mock-ups give ----------------------------------------------------------------------


def test_arrow_postal_code_is_four_digits_and_the_two_letters_are_the_state():
    f = _derived("Arrow (Netherlands)")  # '3528 BJ Utrecht'

    assert (f["ShippingPostalCode"], f["ShippingState_Province"], f["ShippingCity"]) == ("3528", "BJ", "Utrecht")


def test_arrow_name_fields_are_the_billing_box_not_rubrik_or_the_footer():
    f = _derived("Arrow (Netherlands)")

    assert f["Distributor_Name"] == f["Bill_To_Name"] == "Arrow ECS B.V."
    assert f["Ship_To_Name"] == "PQR BV" and f["Account_Name"].startswith("Ministerie van Defensie")


def test_arrow_total_is_the_total_incl_vat_and_the_dollar_sign_is_the_currency():
    f = _derived("Arrow (Netherlands)")

    assert (f["Total_Amount_Raw"], f["Currency"]) == ("1,027,760.93", "USD")


def test_computer_gross_shipping_method_is_the_incoterm_before_the_first_dash():
    f = _derived("Computer Gross spa")  # 'FCA ORIGIN - MAINFREIGHT with contract nr. RUBRIKPAO - Reference: ...'

    assert f["Shipping_Method"] == "FCA ORIGIN"
    assert (f["Shipping_Carrier"], f["Shipping_Account_Number"]) == ("MAINFREIGHT", "RUBRIKPAO")


def test_computer_gross_currency_comes_from_the_dollar_sign():
    assert _derived("Computer Gross spa")["Currency"] == "USD"


def test_computer_gross_distributor_and_end_user_are_the_details_table_columns():
    f = _derived("Computer Gross spa")

    # the sheet: Distributor_Name is the details table's Distributor column, Bill_To_Name the 'Bill to:' row
    assert f["Distributor_Name"] == "COMPUTER GROSS SPA"
    assert f["Bill_To_Name"] == "Computer Gross Spa - Via del Pino 1 - 50053 Empoli"
    seen = _read(f)  # end_user_po is already paired with End_User_Po_Number, so the layer does not add it twice
    assert f["Account_Name"] == "METLAC S.P.A." and seen["End_User_Po_Number"] == "ZM015000004063"


def test_norway_ship_to_is_exclusive_networks_own_logistics_site_not_the_end_user():
    f = _derived("Exclusive Networks (Norway)")

    assert f["Ship_To_Name"] == "Exclusive Networks Norway AS"
    assert (f["ShippingPostalCode"], f["ShippingCity"], f["ShippingCountry"]) == ("2013", "Skjetten", "Norway")
    assert f["Account_Name"] == "Felleskjøpet Agri Sa" and f["Partner_Name"] == "MOVE AS"


def test_norway_end_user_po_drops_the_glued_po_prefix_only_when_a_space_follows_it():
    # 'End user PO3362027' (glued) is 'PO3362027'; the sheet's other case, 'End user PO 3362027', is '3362027'
    glued = compare_fields.extend("Exclusive Networks (Norway)", {"fields": {"comment": "End user PO3362027 // X"}})
    spaced = compare_fields.extend("Exclusive Networks (Norway)", {"fields": {"comment": "End user PO 3362027 // X"}})

    assert glued["fields"]["End_User_Po_Number"] == "PO3362027"
    assert spaced["fields"]["End_User_Po_Number"] == "3362027"


def test_nextgen_reads_the_delivery_block_and_never_the_invoice_address():
    f = _derived("NextGen Distribution Pty Ltd")

    assert f["Ship_To_Name"] == "Australian National University"
    assert (f["ShippingCity"], f["ShippingState_Province"], f["ShippingPostalCode"], f["ShippingCountry"]) == (
        "ACTON", "ACT", "2601", "Australia")
    assert f["Distributor_Name"] == "NEXTGEN Distribution Pty Ltd"
    # NextGen's own invoice e-mail (the parser keeps it as invoice_email) is not any ship-to field
    assert "operations.au@nextgen.group" not in _read(f).values()


def test_nox_phone_is_the_tel_and_never_the_fax():
    f = _derived("NOX Co.,LTD.")  # 'TEL:3-5731-5551 FAX:3-5731-5552'

    assert f["Ship_To_Phone_Number"] == "3-5731-5551"
    assert (f["ShippingPostalCode"], f["ShippingCity"], f["ShippingCountry"]) == ("152-0023", "TOKYO", "JAPAN")


def test_carahsoft_reads_the_ship_to_block_and_the_attn_contact():
    f = _derived("Carahsoft Technology Corp")

    assert f["Ship_To_Name"] == "University of Texas Medical Branch"
    assert f["Ship_To_Contact_Name"] == "Jeff Dubrow"
    assert (f["ShippingCity"], f["ShippingState_Province"], f["ShippingPostalCode"]) == ("Galveston", "TX", "77555")


# ---- fields the PDF does not print stay unchecked ---------------------------------------------------------------


@pytest.mark.parametrize("slug", ["Ingram Micro Canada", "Computer Gross spa", "Innocom Ltd", "Networld Corporation"])
def test_shipping_country_is_not_invented_where_the_sheet_says_it_is_not_printed(slug):
    # the sheet: the agent infers it from the address, so the PDF holds nothing to compare it with
    assert "ShippingCountry" not in {k for k, v in _derived(slug).items() if v}


def test_arrow_end_user_number_is_not_read_as_the_end_user_po():
    # the sheet takes the end-user PO from a 'Comments' line; this sample has none, only 'End user number'
    assert "End_User_Po_Number" not in _derived("Arrow (Netherlands)")


# ---- the layer never changes what the forms use ------------------------------------------------------------------


def test_extend_returns_a_copy_and_leaves_the_parsers_result_alone():
    parsed = {"fields": {"shipping_method": "FCA ORIGIN - MAINFREIGHT with contract nr. X - Reference: y"}, "line_items": []}
    before = json.dumps(parsed, sort_keys=True)

    result = compare_fields.extend("Computer Gross spa", parsed)

    assert json.dumps(parsed, sort_keys=True) == before
    assert result is not parsed and result["fields"]["Shipping_Method"] == "FCA ORIGIN"


def test_a_field_another_key_already_carries_is_not_added_a_second_time():
    # NOX's parser already returns 'end_user' (the end customer, mapped to Account_Name): Compare lists it once
    result = compare_fields.extend("NOX Co.,LTD.", {"fields": {"end_user": "ATS Japan Co. Ltd.", "end_user_po": "3024134"}})

    assert "Account_Name" not in result["fields"]
    assert _read(result["fields"])["End_User_Po_Number"] == "3024134"  # read under the parser's own key


def test_a_distributor_with_no_rules_passes_through_unchanged():
    parsed = {"fields": {"po_number": "X"}, "line_items": [{"part_number": "A"}]}

    assert compare_fields.extend("Exclusive Networks (UK)", parsed) == parsed


def test_an_unreadable_value_is_skipped_not_guessed():
    result = compare_fields.extend("NextGen Distribution Pty Ltd", {"fields": {"delivery_locality": "somewhere odd"}})

    assert not {"ShippingCity", "ShippingPostalCode", "ShippingCountry"} & set(result["fields"])


# ---- end to end ---------------------------------------------------------------------------------------------------


def test_the_compare_endpoint_checks_the_derived_must_fields_against_the_json():
    slug = "NextGen Distribution Pty Ltd"
    path = extractor.find_template_path(slug)
    parsed = extractor.parse_pdf(slug, path, visible_only=True)
    lines = [{"Product_Name": i["part_number"], "Quantity": i["qty"], "Unit_Price": i["unit_cost"]} for i in parsed["line_items"]]
    body = {"Po_Number": "540329", "Ship_To_Name": "Australian National University", "ShippingCity": "ACTON",
            "ShippingPostalCode": "9999", "Currency": "USD", "Line_Items": lines}

    response = TestClient(main.app).post("/api/compare", data={"slug": slug}, files={
        "pdf": ("po.pdf", path.read_bytes(), "application/pdf"),
        "json_file": ("po.json", json.dumps(body).encode(), "application/json")})

    rows = {r["mapping"]["json_field"]: r for r in response.json()["header"] if r.get("mapping") and r["match"] is not None}
    assert rows["Ship_To_Name"]["match"] is True and rows["ShippingCity"]["match"] is True
    assert rows["ShippingPostalCode"]["match"] is False  # the PDF says 2601


def test_a_parser_key_whose_value_was_derived_into_a_sheet_field_is_not_listed_twice():
    # NextGen: delivery_name / delivery_contact have no sheet name; their values now sit on Ship_To_Name / Ship_To_Contact_Name
    path = extractor.find_template_path("NextGen Distribution Pty Ltd")
    parsed = extractor.parse_pdf("NextGen Distribution Pty Ltd", path, visible_only=True)

    fields = compare_fields.extend("NextGen Distribution Pty Ltd", parsed)["fields"]

    assert "delivery_name" not in fields and "delivery_contact" not in fields and "partner" not in fields
    assert fields["Ship_To_Name"] == "Australian National University"
    assert "delivery_name" in parsed["fields"]  # the parser's own result (the edit form's) keeps it


def test_a_block_that_holds_more_than_one_value_is_kept():
    path = extractor.find_template_path("NextGen Distribution Pty Ltd")
    parsed = extractor.parse_pdf("NextGen Distribution Pty Ltd", path, visible_only=True)

    fields = compare_fields.extend("NextGen Distribution Pty Ltd", parsed)["fields"]

    assert "delivery_locality" in fields and "delivery_address" in fields


# ---- names, totals and contacts read from the text the PO prints ---------------------------------------------------


@pytest.mark.parametrize("slug,expected", [
    ("Ingram Micro Canada", "INGRAM MICRO"),                 # the '* INGRAM MICRO *' banner, asterisks dropped
    ("Exclusive Networks (Norway)", "Exclusive Networks Norway AS"),
    ("Innocom Ltd", "Innocom Ltd"),
    ("Carahsoft Technology Corp", "Carahsoft Technology Corp"),
])
def test_distributor_and_bill_to_name_are_the_name_the_po_prints_at_the_top(slug, expected):
    f = _derived(slug)

    assert f["Distributor_Name"] == expected
    if slug != "Carahsoft Technology Corp":  # Carahsoft's layout maps no Bill_To_Name
        assert f["Bill_To_Name"] == expected


def test_networld_total_is_the_dollar_amount_and_its_currency_is_usd():
    f = _derived("Networld Corporation")

    assert (f["Total_Amount_Raw"], f["Currency"]) == ("497,331.32", "USD")


def test_networld_contact_is_read_from_the_parsers_ship_to_block():
    # the raw page text runs its words together ('ContactPerson:KatsujiSakazaki'); the parser's own block is spaced
    assert _derived("Networld Corporation")["Ship_To_Contact_Name"] == "Katsuji Sakazaki"


def test_carahsoft_total_is_the_total_purchase_order_amount():
    assert _derived("Carahsoft Technology Corp")["Total_Amount_Raw"] == "1,526,320.00"


def test_ingram_total_is_left_unchecked_when_the_po_prints_no_total():
    # the stored sample's last page has no total after the final row: nothing is guessed
    assert "Total_Amount_Raw" not in {k for k, v in _derived("Ingram Micro Canada").items() if v}


# ---- the printed total pairs with Total_Amount_Raw when the JSON has both --------------------------------------------


def test_the_printed_total_is_compared_with_total_amount_raw_when_the_json_holds_both():
    parsed = {"fields": {"total": "$139.729,80"}, "line_items": [{"part_number": "A", "qty": "1", "unit_cost": "1", "amount": "1"}]}
    body = {"Total_Amount": "139729.80", "Total_Amount_Raw": "139.729,80",
            "Line_Items": [{"Product_Name": "A", "Quantity": "1", "Unit_Price": "1", "Total_Price": "1"}]}

    out = compare.compare(parsed, json.dumps(body), "0.01", "eu")

    row = next(h for h in out["header"] if h["field"] == "total")
    assert row["json_key"] == "Total_Amount_Raw" and row["match"] is True


# ---- address and contact blocks ------------------------------------------------------------------------------------


def test_ivalue_ship_to_is_read_from_its_own_block_with_a_wrapped_street():
    f = _derived("iValue InfoSolutions Limited")  # 'Mumbai, 400086, Maharashtra, India' is the block's last line

    assert (f["ShippingCity"], f["ShippingPostalCode"], f["ShippingState_Province"], f["ShippingCountry"]) == (
        "Mumbai", "400086", "Maharashtra", "India")
    assert f["ShippingStreet"].startswith("03 Kurla Industrial Estate") and f["ShippingStreet"].endswith("Ghatkopar, West")


def test_ivalue_end_user_po_is_the_customer_po_no_from_the_terms_box():
    f = _derived("iValue InfoSolutions Limited")  # 'Customer PO no: OTSPL/Mum/2025-26/233'

    assert f["customer_po"] == "OTSPL/Mum/2025-26/233"
    assert _read(f)["End_User_Po_Number"] == "OTSPL/Mum/2025-26/233"
    assert f["term_months"] == "36"


def test_ivalue_end_user_po_is_found_when_a_regenerated_po_moves_the_terms_box_to_page_two():
    slug = "iValue InfoSolutions Limited"
    path = extractor.find_template_path(slug)
    parsed = extractor.parse_pdf(slug, path)
    fields = {k: str(v) for k, v in parsed["fields"].items()}
    fields["customer_po"] = "OTSPL/Mum/2025-26/233"
    pdf_bytes = main._build_po_pdf(slug, main.GenerateRequest(fields=fields, line_items=parsed["line_items"]))

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pages = [(page.extract_text() or "") for page in pdf.pages]
    assert "Customer PO no:" not in pages[0] and "Customer PO no:" in pages[-1]  # the situation being tested

    from pathlib import Path
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        regenerated = Path(tmp) / "regenerated.pdf"
        regenerated.write_bytes(pdf_bytes)
        for visible_only in (False, True):
            read = extractor.parse_pdf(slug, regenerated, visible_only=visible_only)
            assert read["fields"]["customer_po"] == "OTSPL/Mum/2025-26/233"
            assert compare_fields._ivalue(read["fields"])[0]["End_User_Po_Number"] == "OTSPL/Mum/2025-26/233"


@pytest.mark.parametrize("page_text, expected", [
    ("Term (Mos): 36\nCustomer PO no: OTSPL/Mum/2025-26/233\nStandard Note:", "OTSPL/Mum/2025-26/233"),
    ("Term (Mos): 36 Customer PO no: OTSPL/Mum/2025-26/233\nStandard Note:", "OTSPL/Mum/2025-26/233"),
    ("| Customer PO no: OTSPL/Mum/2025-26/233\nStandard Note:", "OTSPL/Mum/2025-26/233"),
    ("CUSTOMER PO NO : OTSPL/Mum/2025-26/233\nStandard Note:", "OTSPL/Mum/2025-26/233"),
    ("Customer PO no:\nOTSPL/Mum/2025-26/233\nStandard Note:", "OTSPL/Mum/2025-26/233"),
    ("Customer PO no:\nStandard Note:", ""),  # an empty value must not take the next label for it
    ("Terms and Conditions\nStandard Note:", ""),
])
def test_ivalue_labelled_value_reads_the_customer_po_in_each_layout(page_text, expected):
    from pdf_engine.parsers import ivalue_infosolutions_limited as ivalue

    assert ivalue._labelled([page_text], "Customer PO no:") == expected


@pytest.mark.parametrize("description, expected", [
    ("Rubrik Foundation Edition for M365, per user, Premium Support, Prepay (36 Months)", "36"),
    ("Pooled Data Protection Capacity for M365, per GB, Premium Support, Prepay (36 Months)", "36"),
    ("Premium Support Prepay (36 Months)", "36"),
    ("Support Prepay (12 Month)", "12"),
    ("Support Prepay (60 months)", "60"),
    ("Hardware appliance, 3U chassis", ""),  # hardware and services print no term
    ("Premium Support Prepay (36", ""),  # cut off before the closing bracket: not a term
    ("Prepay (24 Months) and extra (36 Months)", "36"),  # the one at the end of the description wins
])
def test_ivalue_term_is_read_from_the_end_of_the_description(description, expected):
    from pdf_engine.parsers import ivalue_infosolutions_limited as ivalue

    assert ivalue._term_from_description(description) == expected


def test_ivalue_term_is_read_from_a_regenerated_po_including_wrapped_descriptions():
    slug = "iValue InfoSolutions Limited"
    path = extractor.find_template_path(slug)
    parsed = extractor.parse_pdf(slug, path)
    fields = {k: str(v) for k, v in parsed["fields"].items()}
    long_description = (
        "Pooled Data Protection Capacity for M365 for All Retained Data, per GB, Premium Support, Prepay (36 Months)"
    )  # wraps onto several printed lines, with "(36" and "Months)" apart
    items = [
        {"part_number": "RS-UR-FE-MS-PE-PP", "qty": "1", "unit_cost": "36.00", "pct_disc": "0", "unit": "NOS",
         "description": "Rubrik Foundation Edition for M365, per user, Premium Support, Prepay (36 Months)", "terms": "36"},
        {"part_number": "RS-GB-MS-PE-PP", "qty": "5", "unit_cost": "1.80", "pct_disc": "0", "unit": "NOS",
         "description": long_description, "terms": "36"},
        {"part_number": "RH-APPLIANCE-01", "qty": "1", "unit_cost": "1000.00", "pct_disc": "0", "unit": "NOS",
         "description": "Hardware appliance, 3U chassis", "terms": ""},
    ]
    pdf_bytes = main._build_po_pdf(slug, main.GenerateRequest(fields=fields, line_items=items))

    from pathlib import Path
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        regenerated = Path(tmp) / "regenerated.pdf"
        regenerated.write_bytes(pdf_bytes)
        read = extractor.parse_pdf(slug, regenerated, visible_only=True)["line_items"]

    assert [item["terms"] for item in read] == ["36", "36", ""]
    # the description is left as printed; the term is not added to it a second time
    assert read[1]["description"].count("Months") == 1


def test_ivalue_term_compares_against_the_json_term_per_line():
    slug = "iValue InfoSolutions Limited"
    pdf_lines = [
        {"part_number": "RS-A-1", "qty": "1", "unit_cost": "36.00", "amount": "36.00", "terms": "36"},
        {"part_number": "RH-B-2", "qty": "1", "unit_cost": "10.00", "amount": "10.00", "terms": ""},
    ]
    json_lines = [
        {"Product_Name": "RS-A-1", "Quantity": "1", "Unit_Price": "36.00", "Total_Price": "36.00", "Subscription_Term": "12"},
        {"Product_Name": "RH-B-2", "Quantity": "1", "Unit_Price": "10.00", "Total_Price": "10.00", "Subscription_Term": ""},
    ]
    result = compare.compare({"fields": {}, "line_items": pdf_lines}, json.dumps({"Line_Items": json_lines}), "0.01", "")

    first, second = result["lines"]
    assert first["status"] == "mismatch" and "Term differs: PDF 36, JSON 12" in first["comments"]
    assert second["status"] == "match"  # no term on either side


def _ivalue_row(*cells):
    """One item row as pdfplumber words, from (text, x0) cells, all on one line."""
    return [{"text": text, "x0": x0, "x1": x0 + 5.0 * len(text), "top": 400.0} for text, x0 in cells]


def test_ivalue_reads_the_columns_from_the_row_when_the_order_is_not_the_samples():
    from pdf_engine.parsers import ivalue_infosolutions_limited as ivalue

    # Description, Quantity, Unit Price (the sample's order)
    sample_order = _ivalue_row(("1", 32), ("RS-A-1", 46), ("Rubrik", 220), ("Foundation", 245), ("1", 385), ("NOS", 393),
                               ("36.00", 475), ("36.00", 563))
    # Quantity, Unit Price, Item Type, Description (another iValue layout)
    other_order = _ivalue_row(("1", 32), ("RS-A-1", 46), ("1", 152), ("NOS", 160), ("330,012.00", 222), ("Rubrik", 368),
                              ("Customer", 394), ("330,012.00", 543))

    a, b = ivalue._row_layout(sample_order), ivalue._row_layout(other_order)

    assert a["description"][0] < 220 <= a["description"][1] <= 385 and a["qty"][0] <= 385
    assert b["description"][0] < 368 and b["description"][1] <= 543 and b["qty"][0] <= 152
    # a row that is not shaped like an item row falls back to the fixed ranges
    assert ivalue._row_layout(_ivalue_row(("1", 32), ("RS-A-1", 46), ("text", 220))) is None


IVALUE_BULK = Path("/Users/Amara.Maheshkumar/Desktop/PO PDF/Bulk/Ivalue")


@pytest.mark.skipif(not IVALUE_BULK.is_dir(), reason="the iValue sample POs are not on this machine")
@pytest.mark.parametrize("name", ["IVFS2011206-02.pdf", "IVFS2011206-05.pdf", "IVFS2011206-26.pdf"])
def test_ivalue_every_layout_reads_quantity_price_amount_and_term(name):
    from decimal import Decimal

    # -02 is the usual layout; -05 and -26 print Quantity and Unit Price before the description
    read = extractor.parse_pdf("iValue InfoSolutions Limited", IVALUE_BULK / name, visible_only=True)
    items = read["line_items"]

    assert items
    for item in items:
        assert (Decimal(item["qty"]) * Decimal(item["unit_cost"])).quantize(Decimal("0.01")) == Decimal(item["amount"])
        if not item["part_number"].startswith(("RH-", "RC-")):
            assert item["terms"] == "36", item  # every software line prints "(36 Months)"
    # the lines add up to the total the PO prints
    assert sum(Decimal(item["amount"]) for item in items) == Decimal(read["fields"]["total"])


def test_ivalue_labelled_value_looks_on_every_page():
    from pdf_engine.parsers import ivalue_infosolutions_limited as ivalue

    pages = ["Purchase Order\nTotal 100.00", "Terms and Conditions\nCustomer PO no: ABC-1"]

    assert ivalue._labelled(pages, "Customer PO no:") == "ABC-1"


def test_norway_contact_is_the_name_phone_and_email_under_the_shipping_address():
    f = _derived("Exclusive Networks (Norway)")

    assert (f["Ship_To_Contact_Name"], f["Ship_To_Phone_Number"], f["Ship_To_Email"]) == (
        "Marianne Strand", "+47 815 00 819", "mstrand@exclusive-networks.com")


def test_norway_takes_the_contact_from_the_shipping_block_not_the_end_user_block():
    f = _derived("Exclusive Networks (Norway)")

    assert f["Ship_To_Email"] != "magnus.fonn.tomte@felleskjopet.no"  # the end user's contact is in the block above it


def test_innocom_ship_to_name_and_postal_code_are_read_and_the_city_is_not_guessed():
    f = _derived("Innocom Ltd")

    assert (f["Ship_To_Name"], f["ShippingPostalCode"]) == ("InnoCom Ltd", "4952707")
    assert f["ShippingStreet"] == "9 dShimshon St. Petach Tikva"  # the line has no street / city delimiter
    assert "ShippingCity" not in {k for k, v in f.items() if v and k == "ShippingCity"}


def test_networld_ship_to_street_keeps_the_ward_and_the_city_is_the_word_after_it():
    f = _derived("Networld Corporation")  # '6-5-18 HEIWAJIMA OHTA-KU, TOKYO 143-0006'

    assert (f["ShippingStreet"], f["ShippingCity"], f["ShippingPostalCode"]) == ("6-5-18 HEIWAJIMA OHTA-KU", "TOKYO", "143-0006")
    assert f["Ship_To_Contact_Name"] == "Katsuji Sakazaki"


def test_an_address_block_with_no_place_line_adds_no_address_fields():
    result = compare_fields.extend("iValue InfoSolutions Limited", {"fields": {"ship_to": "Some Company\nno place line here"}})

    assert not {"ShippingCity", "ShippingPostalCode", "ShippingState_Province", "ShippingCountry"} & set(result["fields"])
