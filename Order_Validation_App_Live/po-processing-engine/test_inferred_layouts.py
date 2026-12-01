"""Tests for the parsers of the INFERRED layouts (pdf_engine/parsers/inferred_layouts.py) and Compare PDF & JSON on them.

The PDFs are built here from each layout's blank-sample text, so they show the parsers read that text, not that they
read a real PO (none exists for these layouts yet).

Run from this folder:  python -m pytest test_inferred_layouts.py -q
"""

import json

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

import distributors
import main
from pdf_engine import compare, detect, extractor

TABLE = [(20, "Ln"), (60, "Part"), (330, "Qty"), (400, "Unit"), (480, "Amount")]


def _row(n, sku, qty, unit, amount):
    return [(20, n), (60, sku), (330, qty), (400, unit), (480, amount)]


def _build(path, rows):
    pdf = canvas.Canvas(str(path), pagesize=(612, 792))
    y = 760
    for row in rows:
        for x, text in ([(40, row)] if isinstance(row, str) else row):
            pdf.setFont("Helvetica", 9)
            pdf.drawString(x, y, text)
        y -= 14
    pdf.save()


LAYOUTS = {
    "Arrow ECS Canada": dict(
        rows=["ARROW ECS CANADA", "171 SUPERIOR BOULEVARD, MISSISSAUGA ON", "P.O.NUMBER : 123456789012",
              "ORDER DATE : 10/07/2026", "SHIPPING REF: EUPO-AC-0001", "Supplier Quote # : Q-000015",
              "DELIVERY CONTACT NAME: Chris Test", "SHIP VIA", "CHAMPAGNE-GROUND", "PARCEL-GROUND", "ECONO PPD",
              "F.O.B EXW", "All prices and amounts on this order are expressed in: USD", TABLE,
              _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), _row("2", "RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
        fields={"po_number": "123456789012", "po_date": "2026-10-07", "end_user_po_number": "EUPO-AC-0001",
                "quote_number": "Q-000015", "shipping_method": "EXW", "currency": "USD",
                "shipping_carrier": "CHAMPAGNE-GROUND PARCEL-GROUND ECONO PPD"}),
    "pt-ecs-indo-jaya": dict(
        rows=["PT. ECS INDO JAYA", "ecs.com.sg   NPWP 0024143281056000", "POS 100000001", "DATE", "10/7/2026   1 of 2",
              TABLE, _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), [(200, "Prepaid support")],
              _row("2", "RS-HW-SVC-PE-S3", "2", "410.00", "820.00"), "Total 1,920.00", "Refer to Quote Rubrik : Q-000011",
              "End user PO No : EUPO-ECS-0001", "TERMS : 45 days"],
        fields={"po_number": "100000001", "po_date": "2026-10-07", "quote_number": "Q-000011",
                "end_user_po_number": "EUPO-ECS-0001", "payment_terms": "45 days", "total": "1,920.00"}),
    "Exclusive Networks (Singapore)": dict(
        rows=["Exclusive Networks Singapore Pte Ltd", "Kallang Junction, Singapore", "POSG123456  29/8/2025", TABLE,
              _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), _row("2", "RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
        fields={"po_number": "POSG123456", "po_date": "2025-08-29"}),  # day first
    "exclusive-networks-turkey": dict(
        rows=["Exclusive Networks Bilisim A.S.", "Istanbul, Turkey   1750422995", "Order Number : 987654",
              "Order Date : 07/10/2026", "Without Pallets: FedEX International Priority with Account Number 123456789",
              TABLE, _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), _row("2", "RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
        fields={"po_number": "987654", "po_date": "2026-10-07", "shipping_carrier": "FedEX",
                "service_level": "International Priority", "shipping_account_number": "123456789"}),
    "Exclusive Networks (UK)": dict(
        rows=["Exclusive Networks Ltd", "Riverwey Industrial Park, Newman Lane, Alton, UK", "PO # PO123456",
              "Date  8/10/2025", "Please ship via UPS, UPS account number is A1B2C3.",
              "Request shipment on their Deferred service to Alton.", TABLE,
              _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), _row("2", "RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
        fields={"po_number": "PO123456", "po_date": "2025-10-08", "shipping_carrier": "UPS",
                "shipping_account_number": "A1B2C3", "service_level": "Deferred"}),
    "HCL America, Inc.": dict(
        rows=["HCL America Inc.", "2600 Great America Way, Santa Clara, CA 95054   hcltech.com", "ORDER NO. 4500000001",
              "BILL TO:", "HCL America Inc.", "PLANT:", "Test Foods Plant 7", "Site Contact Details:",
              "Pat Test   pat@example.test   +1 000 000 0000", "End customer: Test Foods Inc.",
              [(20, "#"), (50, "Item"), (330, "Qty"), (400, "Unit Price"), (480, "Amount")],
              [(20, "1"), (50, "Product Code RS-BT-FE-PE-PP Rubrik Foundation Edition"), (330, "10"), (400, "100.00"), (480, "1,000.00")],
              [(20, "2"), (50, "Product Code RS-HW-SVC-PE-S3 Rubrik Hardware Service"), (330, "2"), (400, "410.00"), (480, "820.00")],
              "Total 1,820.00", "Comments: Shipping Term: FCA Origin"],
        fields={"po_number": "4500000001", "ship_to_name": "Test Foods Plant 7", "ship_to_contact_name": "Pat Test",
                "ship_to_email": "pat@example.test", "shipping_method": "FCA Origin"}),
    "Mindware (KSA)": dict(
        rows=["MINDWARE FZ LLC", "Purchasing_KSA@Mindware.net   Riyadh, Saudi Arabia",
              "PO No : PO-200001      PO Date : 07/10/2026", "Inco Terms : EML", "Remarks", "Shipping term = FCA",
              "DHL A/C # 123456", TABLE, _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"),
              _row("2", "RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
        # the incoterm is the 'Shipping term' line: 'Inco Terms : EML' only repeats the mode
        fields={"po_number": "PO-200001", "po_date": "2026-10-07", "shipping_method": "FCA", "shipping_carrier": "DHL",
                "shipping_account_number": "123456"}),
    "Mindware (UAE)": dict(
        rows=["MINDWARE FZ LLC", "Mindware Technology Trading LLC, Qusais, Dubai, UAE   mindware.net",
              [(40, "Bill To"), (220, "Ship To"), (400, "PO details")],
              [(40, "Mindware FZ LLC"), (220, "Test Ship Trading LLC"), (400, "PO No : PO-100001")],
              [(220, "Ph : +971 0 000 0000"), (400, "PO Date : 07/10/2026")],
              [(220, "Contact: Omar Test"), (400, "Quote #: Q-000012")],
              [(220, "Email: omar@example.test"), (400, "Mode of Shipment : AIR")],
              [(400, "Inco Terms : FCA")], [(400, "Forwarder : FEDEX(By Air)")],
              [(40, "Supplier"), (220, "Reseller"), (400, "End User")],
              [(40, "Rubrik, Inc."), (220, "Test Reseller LLC"), (400, "Test End User LLC")], [(400, "EU LPO: EULPO-0001")],
              TABLE, _row("1", "RS-BT-FE-PE-PP", "10", "100.00", "1,000.00"), _row("2", "RS-HW-SVC-PE-S3", "2", "410.00", "820.00"),
              "Total 1,820.00"],
        fields={"po_number": "PO-100001", "po_date": "2026-10-07", "quote_number": "Q-000012", "shipping_method": "FCA",
                "shipping_carrier": "FEDEX", "service_level": "By Air", "ship_to_name": "Test Ship Trading LLC",
                "ship_to_contact_name": "Omar Test", "partner_name": "Test Reseller LLC",
                "account_name": "Test End User LLC", "end_user_po_number": "EULPO-0001"}),
    "pt-synnex-metrodata-indonesia": dict(
        rows=["Bill To", "PT. SYNNEX METRODATA INDONESIA", "PO No. / Date  4500000001 / 07.10.2026", "Currency  USD",
              "Payment Terms  45 days", "Quote # : Q-000013", "User PO : EUPO-SM-0001",
              [(20, "No"), (40, "Item Part Number"), (150, "Description"), (260, "Qty"), (290, "Term"), (330, "Unit List"),
               (390, "List Total"), (450, "Disc"), (500, "Net Amount")],
              [(20, "1"), (40, "RS-BT-FE-PE-PP"), (150, "Rubrik Foundation"), (260, "1.200"), (290, "12"), (330, "100,00"),
               (390, "120.000,00"), (450, "10,00"), (500, "108.000,00")], [(150, "Edition Prepaid")],
              [(20, "2"), (40, "RS-HW-SVC-PE-S3"), (150, "Rubrik Hardware Service"), (260, "2"), (290, "12"), (330, "410,00"),
               (390, "820,00"), (450, "5,00"), (500, "779,00")], "TOTAL  USD 108.879,00"],
        fields={"po_number": "4500000001", "po_date": "2026-10-07", "currency": "USD", "quote_number": "Q-000013",
                "end_user_po_number": "EUPO-SM-0001", "total": "108.879,00"}),
    "VSTECS Philippines": dict(
        rows=["VSTECS PHILS INC", "Order Number: 400000001", "(REU)",
              [(20, "Ln"), (60, "Item Number"), (300, "Qty"), (380, "Unit Cost"), (470, "Extended Cost")],
              [(20, "1"), (60, "RUBRS-BT-EDG-PE-PP-ABCD-"), (300, "10"), (380, "100.00"), (470, "1,000.00")],
              [(60, "NP~LE00")], [(60, "Prepay, 60 Months")],
              [(20, "2"), (60, "RUBRH-7404-01-ABCD~IE00"), (300, "1"), (380, "1,500.00"), (470, "1,500.00")],
              [(60, "Rubrik r7404 hardware")], "Total 2,500.00", "QUOTE NO: Q-000014", "RESELLER: Test Reseller Inc",
              "END USER: Test End User Corp", "END USER PO#: EUPO-VS-0001",
              "Ship To: Test Ship Corp ship@example.test, Contact no: +63 000 000 0000"],
        fields={"po_number": "400000001", "quote_number": "Q-000014", "partner_name": "Test Reseller Inc",
                "account_name": "Test End User Corp", "end_user_po_number": "EUPO-VS-0001",
                "ship_to_email": "ship@example.test"}),
}

# (SKU, qty, unit price, amount) per layout, as the parser must return them
LINES = {
    "Arrow ECS Canada": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
    "pt-ecs-indo-jaya": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-HW-SVC-PE-S3", "2", "410.00", "820.00")],
    "Exclusive Networks (Singapore)": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
    "exclusive-networks-turkey": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
    "Exclusive Networks (UK)": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
    "HCL America, Inc.": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-HW-SVC-PE-S3", "2", "410.00", "820.00")],
    "Mindware (KSA)": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-BT-EDG-PE-PP", "5", "20.00", "100.00")],
    "Mindware (UAE)": [("RS-BT-FE-PE-PP", "10", "100.00", "1000.00"), ("RS-HW-SVC-PE-S3", "2", "410.00", "820.00")],
    # Qty 1.200 is 1200 (eu), the unit price is the LIST price and the amount the NET amount
    "pt-synnex-metrodata-indonesia": [("RS-BT-FE-PE-PP", "1200", "100.00", "108000.00"), ("RS-HW-SVC-PE-S3", "2", "410.00", "779.00")],
    # the SKU is read out of the RUB<sku>-<code>~<xx00> wrapper, including one that wraps onto the next line
    "VSTECS Philippines": [("RS-BT-EDG-PE-PP", "10", "100.00", "1000.00"), ("RH-7404-01", "1", "1500.00", "1500.00")],
}


@pytest.fixture(scope="module")
def pdfs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("inferred")
    paths = {}
    for slug, spec in LAYOUTS.items():
        paths[slug] = folder / (slug.replace(" ", "_").replace("(", "").replace(")", "").replace(",", "") + ".pdf")
        _build(paths[slug], spec["rows"])
    return paths


@pytest.mark.parametrize("slug", sorted(LAYOUTS))
def test_the_header_is_read_by_its_labels(pdfs, slug):
    fields = extractor.parse_pdf(slug, pdfs[slug], visible_only=True)["fields"]

    for key, expected in LAYOUTS[slug]["fields"].items():
        assert fields.get(key) == expected, f"{slug}: {key}"


@pytest.mark.parametrize("slug", sorted(LAYOUTS))
def test_the_lines_are_read(pdfs, slug):
    items = extractor.parse_pdf(slug, pdfs[slug], visible_only=True)["line_items"]

    assert [(i["part_number"], i["qty"], i["unit_cost"], i["amount"]) for i in items] == LINES[slug]


@pytest.mark.parametrize("slug", sorted(LAYOUTS))
def test_detection_names_the_distributor_from_the_pdf(pdfs, slug):
    assert detect.from_pdf(pdfs[slug]) == slug


def test_synnex_reads_the_term_and_vstecs_reads_it_from_the_description(pdfs):
    synnex = extractor.parse_pdf("pt-synnex-metrodata-indonesia", pdfs["pt-synnex-metrodata-indonesia"], True)
    vstecs = extractor.parse_pdf("VSTECS Philippines", pdfs["VSTECS Philippines"], True)

    assert [i["terms"] for i in synnex["line_items"]] == ["12", "12"]
    assert [i["terms"] for i in vstecs["line_items"]] == ["60", ""]  # hardware prints no term


def test_dates_come_back_as_iso_so_day_first_and_month_first_cannot_be_mixed_up(pdfs):
    # 07/10/2026 is 7 October for Mindware and Turkey (day first); Arrow Canada prints month first
    mindware = extractor.parse_pdf("Mindware (KSA)", pdfs["Mindware (KSA)"], True)["fields"]["po_date"]
    canada = extractor.parse_pdf("Arrow ECS Canada", pdfs["Arrow ECS Canada"], True)["fields"]["po_date"]

    assert (mindware, canada) == ("2026-10-07", "2026-10-07")


def test_a_pdf_with_no_rows_gives_no_line_items(tmp_path):
    path = tmp_path / "empty.pdf"
    _build(path, ["Exclusive Networks Singapore Pte Ltd", "POSG123456  29/8/2025"])

    assert extractor.parse_pdf("Exclusive Networks (Singapore)", path, True)["line_items"] == []


# ------------------------------------------------------------------------------ Compare end to end


def _json_for(slug):
    lines = [{"Product_Name": sku, "Quantity": qty, "Unit_Price": unit, "Total_Price": amount}
             for sku, qty, unit, amount in LINES[slug]]
    return {"Line_Items": lines, "Po_Number": LAYOUTS[slug]["fields"]["po_number"]}


@pytest.mark.parametrize("slug", sorted(LAYOUTS))
def test_compare_matches_a_json_that_holds_the_same_order(pdfs, slug):
    parsed = extractor.parse_pdf(slug, pdfs[slug], visible_only=True)
    parsed["line_items"] = [{k: v for k, v in i.items() if k != "terms"} for i in parsed["line_items"]]

    result = compare.compare(parsed, json.dumps(_json_for(slug)), "0.01", distributors.number_format(slug))

    assert result["summary"]["matched"] == len(LINES[slug])
    assert result["summary"]["mismatched"] == result["summary"]["only_in_pdf"] == result["summary"]["only_in_json"] == 0


def test_compare_flags_a_wrong_quantity_on_a_new_layout(pdfs):
    slug = "Exclusive Networks (UK)"
    body = _json_for(slug)
    body["Line_Items"][0]["Quantity"] = "11"
    parsed = extractor.parse_pdf(slug, pdfs[slug], visible_only=True)

    result = compare.compare(parsed, json.dumps(body), "0.01", "")

    assert [line["status"] for line in result["lines"]] == ["mismatch", "match"]


def test_the_compare_endpoint_reads_a_new_layout_end_to_end(pdfs):
    slug = "Mindware (UAE)"
    client = TestClient(main.app)

    response = client.post("/api/compare", data={"slug": slug}, files={
        "pdf": ("po.pdf", pdfs[slug].read_bytes(), "application/pdf"),
        "json_file": ("po.json", json.dumps(_json_for(slug)).encode(), "application/json")})

    assert response.status_code == 200
    body = response.json()
    assert body["distributor"]["slug"] == slug
    assert body["summary"]["matched"] == 2
