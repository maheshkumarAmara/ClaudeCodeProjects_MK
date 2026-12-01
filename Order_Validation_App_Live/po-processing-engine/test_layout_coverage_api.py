"""POST /api/compare returns the layout coverage report next to the existing comparison.

Run from this folder:  python -m pytest test_layout_coverage_api.py -q
"""

import json

import pytest
from fastapi.testclient import TestClient

import main
from pdf_engine import extractor

SLUG = "ADN Distribution GmbH"
EXISTING_KEYS = {"summary", "lines", "header", "line_mapping", "distributor"}


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


@pytest.fixture(scope="module")
def sample():
    """The stored sample PO for ADN: its PDF and a JSON built from what the parser reads out of it."""
    path = extractor.find_template_path(SLUG)
    parsed = extractor.parse_pdf(SLUG, path, visible_only=True)
    lines = [{"Product_Name": item.get("sku", ""), "Quantity": str(item.get("qty", "")), "Unit_Price": str(item.get("unit_cost", "")),
              "Subscription_Term": item.get("terms"), "Total_Price": str(item.get("amount", ""))} for item in parsed["line_items"]]
    return path.read_bytes(), lines


def _post(client, pdf: bytes, body: dict):
    return client.post("/api/compare", data={"slug": SLUG, "tolerance": "0.01"},
                       files={"pdf": ("po.pdf", pdf, "application/pdf"), "json_file": ("po.json", json.dumps(body), "application/json")})


def test_compare_returns_coverage_and_keeps_the_existing_result(client, sample):
    pdf, lines = sample
    response = _post(client, pdf, {"purchase_order": {"Distributor_Name": "ADN", "Quote_Number": "", "Line_Items": lines}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert EXISTING_KEYS <= set(body), "the existing comparison result must be unchanged"
    coverage = body["coverage"]
    assert coverage["available"] is True and coverage["layout_id"] == "adn/germany"
    missed = {row["field"] for row in coverage["missed"]}
    assert "Quote_Number" in missed and "Po_Number" in missed  # blank and absent Must fields
    assert "Distributor_Name" not in missed  # filled


def test_coverage_for_a_distributor_without_a_layout_is_a_reported_gap_not_an_error(client, sample, monkeypatch):
    pdf, lines = sample
    monkeypatch.setitem(main.config.DISTRIBUTORS, "ADN Distribution GmbH", "ADN Distribution GmbH")
    from pdf_engine import layout_coverage
    monkeypatch.setattr(layout_coverage, "layout_for", lambda slug: None)
    response = _post(client, pdf, {"Line_Items": lines})
    assert response.status_code == 200
    assert response.json()["coverage"]["available"] is False
