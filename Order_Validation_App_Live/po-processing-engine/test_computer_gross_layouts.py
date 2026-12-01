"""Tests for the Computer Gross spa parser on layouts other than the stored sample.

The stored sample is read by positions measured on one real PO. The Drive sample (Computer_Gross_Italy__MAPPED) prints
the same form with a larger PO number and different spacing, so the parser also reads by label. These PDFs are built
here from that sample's text; they show the labels are read, not that a real Drive PDF reads (only its text was
available).

Run from this folder:  python -m pytest test_computer_gross_layouts.py -q
"""

import json

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

import main
from pdf_engine import extractor

SLUG = "Computer Gross spa"

# Columns are spaced so a value never runs into the next column, as on a real PO.
DRIVE_LIKE = [
    (40, 560, "Date: 07/10/2026"), (40, 546, "Pagamento: 30 Net"), (40, 532, "Bill to: COMPUTER GROSS ITALIA SPA"),
    (40, 470, "Distributor"), (230, 470, "Reseller"), (420, 470, "End User"), (610, 470, "SHIP TO"),
    (40, 450, "Company Name: COMPUTER GROSS"), (230, 450, "Company Name: Test Reseller Srl"),
    (420, 450, "Company Name: Test End User SpA"), (610, 450, "Company Name: Test Ship Srl"),
    (610, 436, "Address: Via Prova 1"), (610, 422, "City: FORLI FC"), (610, 408, "Postal Code: 47122"),
    (610, 394, "Contact Person: Mario Test"), (610, 380, "Tel: +39 000 0000000"), (610, 366, "E-mail: mario@example.test"),
    (40, 330, "Quote ID: Q-000002"), (40, 316, "END USER PO  EUPO-0001"),
    (40, 270, "Part Number"), (200, 270, "Description"), (420, 270, "Quantity"), (490, 270, "TERM"),
    (600, 270, "Price Disti"), (700, 270, "Total"),
    (40, 254, "RS-BT-FE-PE-PP"), (200, 254, "Rubrik Foundation Edition Prepaid"), (430, 254, "6"), (490, 254, "36"),
    (600, 254, "$180,50"), (700, 254, "$1.083,00"),
    (40, 238, "RS-HW-SVC-PE-S3"), (200, 238, "Rubrik Hardware Service S3"), (430, 238, "2"), (600, 238, "$410,00"), (700, 238, "$820,00"),
    (600, 200, "TOTAL"), (700, 200, "$1.903,00"),
]


def _build(path, po_size=10, po_dy=0.0):
    pdf = canvas.Canvas(str(path), pagesize=(842, 595))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(40, 575, "Ordine di acquisto nr.:")
    pdf.setFont("Helvetica-Bold", po_size)
    pdf.drawString(150, 575 + po_dy, "9000001")
    for x, y, text in DRIVE_LIKE:
        pdf.setFont("Helvetica", 9)
        pdf.drawString(x, y, text)
    pdf.save()


@pytest.fixture
def drive_pdf(tmp_path):
    path = tmp_path / "drive_like.pdf"
    _build(path, po_size=14)
    return path


# ---- the PO number --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [9, 10, 12, 14, 16, 18])
def test_the_po_number_is_read_whatever_size_it_prints_in(tmp_path, size):
    path = tmp_path / "po.pdf"
    _build(path, po_size=size)

    assert extractor.parse_pdf(SLUG, path, visible_only=True)["fields"]["po_number"] == "9000001"


def test_the_stored_sample_still_reads_its_po_number():
    path = extractor.find_template_path(SLUG)

    fields = extractor.parse_pdf(SLUG, path, visible_only=True)["fields"]

    assert fields["po_number"] == "35008/139930" and fields["po_date"] == "20/03/2026"


# ---- the details table and the end-user PO, read by label ------------------------------------------------------


def test_the_details_table_is_read_by_label_in_each_column(drive_pdf):
    fields = extractor.parse_pdf(SLUG, drive_pdf, visible_only=True)["fields"]

    assert fields["distributor_company"] == "COMPUTER GROSS"
    assert fields["reseller_company"] == "Test Reseller Srl"
    assert fields["end_user_company"] == "Test End User SpA"
    assert fields["ship_to_company"] == "Test Ship Srl"


def test_the_ship_to_column_is_read_in_full(drive_pdf):
    fields = extractor.parse_pdf(SLUG, drive_pdf, visible_only=True)["fields"]

    assert (fields["ship_to_address"], fields["ship_to_city"], fields["ship_to_postal_code"]) == ("Via Prova 1", "FORLI FC", "47122")
    assert (fields["ship_to_contact"], fields["ship_to_phone"], fields["ship_to_email"]) == (
        "Mario Test", "+39 000 0000000", "mario@example.test")


def test_the_end_user_po_is_read_by_its_label(drive_pdf):
    assert extractor.parse_pdf(SLUG, drive_pdf, visible_only=True)["fields"]["end_user_po"] == "EUPO-0001"


def test_the_line_items_are_found_by_their_part_numbers(drive_pdf):
    items = extractor.parse_pdf(SLUG, drive_pdf, visible_only=True)["line_items"]

    assert [(i["part_number"], i["qty"], i["unit_cost"], i["terms"]) for i in items] == [
        ("RS-BT-FE-PE-PP", "6", "180.50", "36"), ("RS-HW-SVC-PE-S3", "2", "410.00", "")]


def test_the_stored_sample_is_read_exactly_as_before():
    # the label reads only fill what the position reads left empty: the real PO must not change
    path = extractor.find_template_path(SLUG)

    parsed = extractor.parse_pdf(SLUG, path, visible_only=True)
    f = parsed["fields"]

    assert (f["distributor_company"], f["reseller_company"], f["end_user_company"], f["ship_to_company"]) == (
        "COMPUTER GROSS SPA", "SERENNO CYBERSECURITY SRL", "METLAC S.P.A.", "SERENNO CYBERSECURITY SRL")
    assert f["end_user_po"] == "ZM015000004063" and f["ship_to_postal_code"] == "20159"
    assert len(parsed["line_items"]) == 6


# ---- end to end -------------------------------------------------------------------------------------------------


def test_compare_finds_the_po_number_and_the_must_fields_in_a_drive_style_pdf(drive_pdf):
    body = {"Po_Number": "9000001", "Account_Name": "Test End User SpA", "Ship_To_Name": "Test Ship Srl",
            "End_User_Po_Number": "EUPO-0001", "Quote_Number": "Q-000002",
            "Line_Items": [{"Product_Name": "RS-BT-FE-PE-PP", "Quantity": "6", "Unit_Price": "180.50"},
                           {"Product_Name": "RS-HW-SVC-PE-S3", "Quantity": "2", "Unit_Price": "410.00"}]}

    response = TestClient(main.app).post("/api/compare", data={"slug": SLUG}, files={
        "pdf": ("po.pdf", drive_pdf.read_bytes(), "application/pdf"),
        "json_file": ("po.json", json.dumps(body).encode(), "application/json")})

    assert response.status_code == 200
    rows = {r["mapping"]["json_field"]: r for r in response.json()["header"] if r.get("mapping") and r["match"] is not None}
    assert rows["Po_Number"]["match"] is True
    assert rows["Ship_To_Name"]["match"] is True and rows["Account_Name"]["match"] is True
    assert rows["End_User_Po_Number"]["match"] is True


def test_a_line_whose_part_number_is_not_a_rubrik_sku_is_kept():
    # the stored sample's sixth row is 'ONE-TIME-SPECIAL': a row is real when it has a quantity, whatever its part number
    items = extractor.parse_pdf(SLUG, extractor.find_template_path(SLUG), visible_only=True)["line_items"]

    assert [i["part_number"] for i in items][-1] == "ONE-TIME-SPECIAL"
    assert [i["qty"] for i in items][-1] == "1"
