"""Tests for the Compare PDF & JSON logic (pdf_engine/compare.py) and its endpoints (main.py).

Run from this folder:  python -m pytest test_compare.py -q
"""

import asyncio
import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

import distributors
import main
from pdf_engine import compare, extractor

ADN = "ADN Distribution GmbH"


def _line(sku="RS-A-1", qty="2", unit="10.00", amount="20.00", terms="12", **extra):
    return {"part_number": sku, "qty": qty, "unit_cost": unit, "amount": amount, "terms": terms, **extra}


def _json_line(sku="RS-A-1", qty="2", unit="10.00", amount="20.00", terms="12"):
    return {"Product_Name": sku, "Quantity": qty, "Unit_Price": unit, "Total_Price": amount, "Subscription_Term": terms}


def _compare(pdf_lines, json_lines, fields=None, number_format="", tolerance="0.01", header=None):
    parsed = {"fields": fields or {}, "line_items": pdf_lines}
    body = {"Line_Items": json_lines, **(header or {})}
    return compare.compare(parsed, json.dumps(body), tolerance, number_format)


# ----------------------------------------------------------------------------- number parsing


@pytest.mark.parametrize("text,expected", [
    ("1,200.50", "1200.50"), ("1.200,50", "1200.50"), ("USD 1,000.00", "1000.00"), ("12", "12"),
    ("1,234", "1234"), ("12,5", "12.5"), ("-3.25", "-3.25"),
])
def test_to_number_guesses_the_marks_without_a_format(text, expected):
    assert compare.to_number(text) == Decimal(expected)


def test_to_number_without_a_format_reads_a_lone_dot_as_a_decimal_point():
    assert compare.to_number("22.330") == Decimal("22.330")  # 22.33, the documented default


@pytest.mark.parametrize("text,expected", [
    ("22.330", "22330"), ("1.440", "1440"), ("1.643.752,66 USD", "1643752.66"), ("12,5", "12.5"),
    ("1216.80", "1216.80"), ("0.470", "0.470"), ("$139.729,80", "139729.80"),
])
def test_to_number_with_the_eu_format_reads_dot_thousands_and_comma_decimals(text, expected):
    assert compare.to_number(text, "eu") == Decimal(expected)


@pytest.mark.parametrize("value", [None, True, "n/a", "", "—"])
def test_to_number_returns_none_for_non_numbers(value):
    assert compare.to_number(value) is None


# ------------------------------------------------------------------- header amounts and format




def test_eu_format_matters_for_a_header_amount_that_is_not_compared_as_printed():
    fields = {"total_price": "1.440"}  # subtotal printed with a dot-thousands mark
    header = {"subtotal": "1440.00"}

    wrong = _compare([_line()], [_json_line()], fields, "", header=header)
    right = _compare([_line()], [_json_line()], fields, "eu", header=header)

    assert [h["match"] for h in wrong["header"] if h["field"] == "total_price"] == [False]  # read as 1.44
    assert [h["match"] for h in right["header"] if h["field"] == "total_price"] == [True]


def test_line_values_are_never_reinterpreted_by_the_format():
    # a parser already returned plain numbers: '1.44' must stay 1.44 on an EU distributor, not become 144
    result = _compare([_line(qty="1", unit="1.44", amount="1.44")], [_json_line(qty="1", unit="1.44", amount="1.44")], {}, "eu")

    assert result["lines"][0]["status"] == "match"


# -------------------------------------------------------------------------------- line matching


def test_identical_lines_match():
    result = _compare([_line()], [_json_line()])

    assert result["lines"][0]["status"] == "match" and result["summary"]["matched"] == 1


def test_a_changed_quantity_is_a_mismatch_with_a_comment():
    result = _compare([_line()], [_json_line(qty="3")])

    line = result["lines"][0]
    assert line["status"] == "mismatch" and line["fields"]["qty"]["match"] is False
    assert "Quantity differs" in line["comments"][0]


def test_numbers_within_the_tolerance_are_equal():
    assert _compare([_line(unit="10.00")], [_json_line(unit="10.01")])["lines"][0]["status"] == "match"
    assert _compare([_line(unit="10.00")], [_json_line(unit="10.02")])["lines"][0]["status"] == "mismatch"
    assert _compare([_line(unit="10.00")], [_json_line(unit="10.40")], tolerance="0.5")["lines"][0]["status"] == "match"


def test_terms_compare_by_months_whatever_the_wording():
    result = _compare([_line(terms="18 Months (2/01/2026 - 30/06/2027)")], [_json_line(terms="18")])

    assert result["lines"][0]["status"] == "match"


def test_a_sku_only_on_one_side_is_reported_on_that_side():
    result = _compare([_line(sku="RS-ONLY-PDF")], [_json_line(sku="RS-ONLY-JSON")])

    assert sorted(line["status"] for line in result["lines"]) == ["only_json", "only_pdf"]
    assert (result["summary"]["only_in_pdf"], result["summary"]["only_in_json"]) == (1, 1)


def test_repeated_skus_pair_with_their_closest_line_so_a_dropped_line_does_not_shift_the_rest():
    pdf = [_line(qty="1", amount="10.00"), _line(qty="2", amount="20.00"), _line(qty="3", amount="30.00")]
    json_lines = [_json_line(qty="1", amount="10.00"), _json_line(qty="3", amount="30.00")]  # the qty-2 line is missing

    result = _compare(pdf, json_lines)

    assert [line["status"] for line in result["lines"]] == ["match", "only_pdf", "match"]


def test_a_sku_that_lost_its_hyphens_to_a_wrap_pairs_and_is_flagged_as_misspelled():
    result = _compare([_line(sku="R7K-PE-S3")], [_json_line(sku="R7KPE-S3")])

    assert len(result["lines"]) == 1  # one paired line, not "only in PDF" plus "only in JSON"
    line = result["lines"][0]
    assert line["status"] == "mismatch"
    assert line["comments"][0].startswith("SKU is spelled differently")
    assert 'PDF "R7K-PE-S3"' in line["comments"][0] and 'JSON "R7KPE-S3"' in line["comments"][0]
    assert line["fields"]["qty"]["match"] is True  # the numbers still agree


def test_skus_differing_only_in_case_or_spacing_are_the_same_sku_and_not_flagged():
    result = _compare([_line(sku="RS-A-1")], [_json_line(sku="rs-a-1 ")])

    assert result["lines"][0]["status"] == "match" and result["lines"][0]["comments"] == []


def test_different_skus_are_not_paired_by_the_loose_key():
    result = _compare([_line(sku="RS-A-1")], [_json_line(sku="RS-A-2")])

    assert sorted(line["status"] for line in result["lines"]) == ["only_json", "only_pdf"]


def test_an_as_printed_value_is_compared_exactly():
    pdf = [_line(unit="210.6000", unit_cost_as_printed="210,6000")]

    assert _compare(pdf, [_json_line(unit="210,6000")])["lines"][0]["fields"]["unit_cost"]["match"] is True
    assert _compare(pdf, [_json_line(unit="210.6000")])["lines"][0]["fields"]["unit_cost"]["match"] is False


# ---------------------------------------------------------------------------------- header rows


def test_header_fields_use_the_alias_tables_and_parse_dates():
    fields = {"po_number": "4500123", "order_date": "13.08.2025"}
    header = {"PoNumber": "4500123", "PoDate": "2025-08-13"}

    rows = {h["field"]: h for h in _compare([_line()], [_json_line()], fields, header=header)["header"]}

    assert rows["po_number"]["match"] is True and rows["order_date"]["match"] is True


def test_header_fields_found_on_one_side_only_are_listed_but_not_counted_as_compared():
    result = _compare([_line()], [_json_line()], {"currency": "USD"}, header={"Quote_Number": "Q-1"})

    sides = {h["field"]: h.get("side") for h in result["header"]}
    assert sides == {"currency": "only_pdf", "Quote_Number": "only_json"}
    assert result["summary"]["header_compared"] == 0 and result["summary"]["header_not_compared"] == 2


# --------------------------------------------------------------------------------------- checksum


def test_lines_that_add_up_to_the_printed_subtotal_reconcile():
    pdf = [_line(amount="20.00"), _line(sku="RS-B-1", qty="1", unit="30.00", amount="30.00")]

    checksum = _compare(pdf, [_json_line()], {"total_price": "50.00"})["checksum"]

    assert checksum["ok"] is True and checksum["basis"] == "subtotal"
    assert (checksum["expected"], checksum["pdf_line_sum"], checksum["gap"]) == ("50.00", "50.00", "0.00")
    assert checksum["comment"] == ""


def test_lines_that_do_not_add_up_are_reported_with_the_gap():
    pdf = [_line(amount="20.00"), _line(sku="RS-B-1", qty="1", unit="30.00", amount="30.00")]

    checksum = _compare(pdf, [_json_line()], {"total": "80.00"})["checksum"]

    assert checksum["ok"] is False and checksum["basis"] == "total"
    assert checksum["gap"] == "30.00" and "add up to 50.00" in checksum["comment"]


def test_the_checksum_uses_the_candidate_closest_to_the_line_sum():
    pdf = [_line(amount="100.00")]

    # total 110 less tax 10 is 100: the lines reconcile with the total net of tax
    checksum = _compare(pdf, [_json_line()], {"total": "110.00", "tax": "10.00"})["checksum"]

    assert checksum["ok"] is True and checksum["basis"] == "total less tax"


def test_the_checksum_reads_an_eu_total_with_the_eu_format_and_reports_the_json_sum_too():
    pdf = [_line(amount="1440.00")]

    checksum = _compare(pdf, [_json_line(amount="1000.00")], {"total": "1.440,00 USD"}, "eu")["checksum"]

    assert checksum["ok"] is True and checksum["expected"] == "1440.00"
    assert checksum["json_ok"] is False and checksum["json_line_sum"] == "1000.00"


def test_a_line_without_an_amount_counts_as_quantity_times_unit_price():
    pdf = [_line(qty="3", unit="10.00", amount="")]

    assert _compare(pdf, [_json_line()], {"total": "30.00"})["checksum"]["ok"] is True


def test_the_checksum_allows_rounding_per_line_but_no_more():
    pdf = [_line(sku=f"RS-{i}", amount="10.00") for i in range(10)]

    assert _compare(pdf, [_json_line()], {"total": "100.04"})["checksum"]["ok"] is True  # 4 cents over 10 lines
    assert _compare(pdf, [_json_line()], {"total": "100.50"})["checksum"]["ok"] is False


def test_there_is_no_checksum_when_the_pdf_prints_no_total():
    assert _compare([_line()], [_json_line()], {"currency": "USD"})["checksum"] is None


# ------------------------------------------------------------------------- distributor formats


def test_parser_driven_distributors_declare_their_number_format_on_the_registry():
    assert distributors.number_format(ADN) == "eu"
    assert distributors.number_format("Computer Gross spa") == "eu"
    assert distributors.number_format("NOX Co.,LTD.") == ""
    assert distributors.number_format("Innocom Ltd") == ""


def test_layout_driven_distributors_take_their_format_from_the_layout():
    assert distributors.number_format("exclusive-networks-south-africa") == ""  # its layout says number_style "us"
    assert distributors.number_format("arrow-ecs-sau") == "eu"  # its layout says number_style "eu"


def test_an_unknown_distributor_has_no_format():
    assert distributors.number_format("nope") == "" and distributors.number_format(None) == ""


# ---------------------------------------------------------------------------------- the endpoint


def _pdf(pages=1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


@pytest.fixture(scope="module")
def adn_sample():
    """The stored ADN sample PO and a JSON built from what the parser reads out of it. ADN's unit price is compared
    exactly as printed ('210,6000'), as the extraction agent publishes it."""
    path = extractor.find_template_path(ADN)
    parsed = extractor.parse_pdf(ADN, path, visible_only=True)
    lines = [{"Product_Name": i.get("part_number", ""), "Quantity": i.get("qty", ""),
              "Unit_Price": i.get("unit_cost_as_printed", i.get("unit_cost", "")),
              "Total_Price": i.get("amount", ""), "Subscription_Term": i.get("terms", "")} for i in parsed["line_items"]]
    return path.read_bytes(), parsed, lines


def _post(client, pdf: bytes, body, slug=ADN):
    return client.post("/api/compare", data={"slug": slug, "tolerance": "0.01"},
                       files={"pdf": ("po.pdf", pdf, "application/pdf"),
                              "json_file": ("po.json", body if isinstance(body, bytes) else json.dumps(body), "application/json")})


def test_the_endpoint_returns_the_checksum_and_applies_the_distributors_format(client, adn_sample):
    pdf, parsed, lines = adn_sample

    response = _post(client, pdf, {"Total_Amount": "1643752.66", "Line_Items": lines})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["checksum"]["ok"] is True and body["checksum"]["expected"] == "1643752.66"
    assert body["summary"]["matched"] == 30  # amounts and quantities line up with what the parser read


def test_the_endpoint_keeps_its_existing_result_keys(client, adn_sample):
    pdf, _, lines = adn_sample

    keys = set(_post(client, pdf, {"Line_Items": lines}).json())

    assert {"summary", "lines", "header", "line_mapping", "distributor", "coverage", "checksum"} <= keys


def test_a_pdf_over_the_page_limit_is_refused_before_any_parser_opens_it(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_COMPARE_PDF_PAGES", 3)

    response = _post(client, _pdf(pages=4), {"Line_Items": [_json_line()]})

    assert response.status_code == 413 and "4 pages" in response.json()["detail"]


def test_a_pdf_at_the_page_limit_is_not_refused_for_its_size(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_COMPARE_PDF_PAGES", 3)

    response = _post(client, _pdf(pages=3), {"Line_Items": [_json_line()]})

    assert response.status_code != 413


def test_an_upload_over_the_size_limit_is_refused_while_reading(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)

    response = _post(client, _pdf() + b"0" * 2048, {"Line_Items": [_json_line()]})

    assert response.status_code == 413 and "20 MB" in response.json()["detail"]


def test_an_oversized_json_is_refused_too(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)

    response = _post(client, _pdf(), b'{"x": "' + b"a" * 2048 + b'"}')

    assert response.status_code == 413


def test_the_detect_endpoint_applies_the_same_limits(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_COMPARE_PDF_PAGES", 2)

    response = client.post("/api/compare/detect", files={"pdf": ("po.pdf", _pdf(pages=3), "application/pdf")})

    assert response.status_code == 413


def test_bad_input_keeps_its_existing_errors(client, adn_sample):
    pdf, _, lines = adn_sample

    assert _post(client, b"not a pdf", {"Line_Items": lines}).status_code == 400
    assert _post(client, pdf, b"{not json").status_code == 400
    assert _post(client, pdf, {"Line_Items": lines}, slug="Nope").status_code == 400
    assert client.post("/api/compare", data={"slug": ADN},
                       files={"pdf": ("po.pdf", b"", "application/pdf"),
                              "json_file": ("po.json", b"", "application/json")}).status_code == 400


def test_a_parse_that_runs_past_the_time_limit_returns_504(client, adn_sample, monkeypatch):
    pdf, _, lines = adn_sample
    monkeypatch.setattr(main, "COMPARE_TIMEOUT_S", 0.05)

    def slow(*args):
        import time
        time.sleep(0.5)

    monkeypatch.setattr(main, "_parse_for_compare", slow)

    response = _post(client, pdf, {"Line_Items": lines})

    assert response.status_code == 504 and "longer than" in response.json()["detail"]


def test_parsing_does_not_block_the_event_loop(adn_sample, monkeypatch):
    """While a slow parse runs in its worker thread, the loop keeps serving other work."""
    import time

    def slow(*args):
        time.sleep(0.3)
        return "x"

    async def scenario():
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.02)
                ticks += 1

        task = asyncio.create_task(ticker())
        await main._in_worker(slow)
        task.cancel()
        return ticks

    assert asyncio.run(scenario()) >= 5  # a blocked loop would have counted none


# ------------------------------------------------------------ parser keys that hold a Must field under another name


@pytest.mark.parametrize("pdf_key,json_key,value", [
    ("end_user_po", "End_User_Po_Number", "PO6035540"),
    ("end_user_name", "Account_Name", "INTACT FINANCIAL CORPORATION"),
    ("ship_to_contact_email", "Ship_To_Email", "JOSEPH.EFFIOM@INTACT.NET"),
    ("shipping_terms", "Shipping_Method", "FCA ORIGIN"),
    ("shipping_term", "Shipping_Method", "FCA Origin"),
    ("end_user", "Account_Name", "ATS Japan Co. Ltd."),
    ("ship_to_contact", "Ship_To_Contact_Name", "Martijn van Yperen"),
    ("ship_to_phone", "Ship_To_Phone_Number", "0306629729"),
])
def test_a_parser_key_with_a_different_name_is_paired_with_its_json_field(pdf_key, json_key, value):
    result = _compare([_line()], [_json_line()], {pdf_key: value}, header={json_key: value})

    rows = [h for h in result["header"] if h["field"] == pdf_key]
    assert [(r["json_key"], r["match"]) for r in rows] == [(json_key, True)]


def test_a_different_value_under_a_renamed_key_is_a_mismatch():
    result = _compare([_line()], [_json_line()], {"end_user_po": "PO6035540"}, header={"End_User_Po_Number": "PO999"})

    assert [h["match"] for h in result["header"] if h["field"] == "end_user_po"] == [False]


def test_an_unconfirmed_key_is_not_paired_so_it_cannot_be_compared_against_the_wrong_value():
    # Arrow's end_user_number also appears as reseller_order_reference: which field it is was not confirmed
    result = _compare([_line()], [_json_line()], {"end_user_number": "50014723"}, header={"End_User_Po_Number": "EU-1"})

    assert all(h["match"] is None for h in result["header"] if h["field"] == "end_user_number")


def test_the_endpoint_lists_a_must_field_the_pdf_could_not_check(tmp_path):
    from pdf_engine import layout_coverage

    slug = "Mindware (UAE)"
    import test_inferred_layouts as t

    pdf = tmp_path / "po.pdf"
    t._build(pdf, t.LAYOUTS[slug]["rows"])
    client = TestClient(main.app)
    response = client.post("/api/compare", data={"slug": slug}, files={
        "pdf": ("po.pdf", pdf.read_bytes(), "application/pdf"),
        "json_file": ("po.json", json.dumps(t._json_for(slug)).encode(), "application/json")})

    body = response.json()
    unchecked = {r["field"] for r in body["header"] if r.get("side") == layout_coverage.PDF_UNCHECKED}
    assert {"Distributor_Name", "Bill_To_Name", "Currency"} <= unchecked
    assert body["summary"]["header_pdf_unchecked"] == len(unchecked)
    assert body["coverage"]["expected"] == body["coverage"]["header_expected"] + body["coverage"]["line_expected"]


# ------------------------------------------------------------ the as-printed total is for the EU number style only


@pytest.mark.parametrize("printed,in_json", [("USD 684,613.43", "684613.43"), ("$119,598.64", "119598.64"), ("189,805.58", "189805.58")])
def test_a_us_style_total_with_a_currency_mark_compares_as_a_number(printed, in_json):
    result = _compare([_line()], [_json_line()], {"total": printed}, "", header={"Total_Amount": in_json})

    assert [h["match"] for h in result["header"] if h["field"] == "total"] == [True]






def test_the_printed_total_is_paired_with_total_amount():
    result = _compare([_line()], [_json_line()], {"total": "1,440.00"}, "", header={"Total_Amount": "1440.00"})

    row = next(h for h in result["header"] if h["field"] == "total")
    assert row["mapping"]["json_field"] == "Total_Amount_Raw" and row["mapping"]["requirement"] == "Must"






def test_a_total_with_no_figure_on_either_side_is_not_a_match():
    result = _compare([_line()], [_json_line()], {"total": "n/a"}, "eu", header={"Total_Amount_Raw": "tbd"})

    assert [h["match"] for h in result["header"] if h["field"] == "total"] == [False]


# ------------------------------------------------------------ totals are compared on their digits only


def _total_match(pdf_total, json_total, number_format="", json_key="Total_Amount"):
    result = _compare([_line()], [_json_line()], {"total": pdf_total}, number_format, header={json_key: json_total})
    return [h["match"] for h in result["header"] if h["field"] == "total"]


@pytest.mark.parametrize("pdf_total,json_total", [
    ("USD 2,101,830.92", "2101830.92"),      # the NextGen case in the screenshot
    ("$2,101,830.92", "2101830.92"),
    ("2.101.830,92 USD", "2101830.92"),      # EU style: the dots and the comma carry no meaning
    ("101.340,00 USD", "101340.00"),         # ADN: no longer a difference
    ("$139.729,80", "139.729,80"),
    ("189,805.58", "189805.58"),
    ("USD 684,613.43", "Total USD 684613.43"),
])
def test_a_total_matches_when_its_digits_match_whatever_the_symbols_and_separators(pdf_total, json_total):
    assert _total_match(pdf_total, json_total) == [True]


@pytest.mark.parametrize("number_format", ["", "eu"])
def test_the_digit_rule_applies_to_every_number_format(number_format):
    assert _total_match("USD 2,101,830.92", "2101830.92", number_format) == [True]


@pytest.mark.parametrize("pdf_total,json_total", [
    ("USD 2,101,830.92", "2101830.93"),      # one cent apart
    ("USD 2,101,830.92", "2101831.92"),
    ("USD 2,101,830.92", "21018.30"),        # a prefix of the digits is not a match: there is no 'contains' test
    ("USD 2.10", "21018.30"),
])
def test_a_total_whose_digits_differ_is_a_mismatch(pdf_total, json_total):
    assert _total_match(pdf_total, json_total) == [False]


def test_a_total_with_no_digits_on_either_side_is_not_a_match():
    assert _total_match("n/a", "tbd") == [False]
    assert _total_match("USD 100.00", "") == [False]


def test_the_comment_on_a_total_mismatch_shows_the_digits_that_were_compared():
    result = _compare([_line()], [_json_line()], {"total": "USD 2,101,830.92"}, "", header={"Total_Amount": "2101830.93"})

    row = next(h for h in result["header"] if h["field"] == "total")
    assert "digits only" in row["comment"] and "210183092" in row["comment"] and "210183093" in row["comment"]


def test_a_total_pairs_with_total_amount_raw_before_total_amount_and_compares_on_digits():
    body = {"Total_Amount": "139729.80", "Total_Amount_Raw": "139.729,80"}
    result = _compare([_line()], [_json_line()], {"total": "$139.729,80"}, "eu", header=body)

    row = next(h for h in result["header"] if h["field"] == "total")
    assert row["json_key"] == "Total_Amount_Raw" and row["match"] is True
