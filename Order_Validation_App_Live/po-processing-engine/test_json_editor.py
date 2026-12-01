"""Tests for the JSON Editor page (templates/json_editor.html + static/json_editor.{js,css}).

The editor runs entirely in the browser, so the server only serves the page and its two static files.
These tests check that the page is served and linked, that every element the script looks up exists in
the markup (a missing id would stop the whole script), and that the old counting API is gone.

Run from this folder:  python -m pytest test_json_editor.py -q
"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)
HERE = Path(__file__).parent


def test_page_and_static_files_are_served():
    page = client.get("/json-editor")
    assert page.status_code == 200
    assert "JSON Editor" in page.text
    for label in ("Tree", "Text", "Flow Chart", "Expand All", "Collapse All", "Copy JSON"):
        assert label in page.text
    assert client.get("/static/json_editor.js").status_code == 200
    assert client.get("/static/json_editor.css").status_code == 200


def test_header_link_is_on_the_main_page():
    home = client.get("/").text
    assert 'href="/json-editor"' in home
    assert "JSON Editor" in home


def test_every_element_the_script_looks_up_exists_in_the_page():
    script = (HERE / "static" / "json_editor.js").read_text(encoding="utf-8")
    html = (HERE / "templates" / "json_editor.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'getElementById\("([\w-]+)"\)', script))
    # The PDF export looks up a <style> tag it creates itself when it is missing; it is not page markup.
    ids -= set(re.findall(r'tag\.id = "([\w-]+)"', script))
    assert ids, "the script should look elements up by id"
    missing = sorted(i for i in ids if f'id="{i}"' not in html)
    assert not missing, f"ids the script needs but the page does not have: {missing}"


def test_the_page_loads_its_own_assets():
    html = client.get("/json-editor").text
    assert "/static/json_editor.js" in html
    assert "/static/json_editor.css" in html


def test_old_counter_pages_and_api_are_gone():
    assert client.get("/json-counter").status_code == 404
    assert client.post("/api/json-counter", files={"json_file": ("a.json", b"{}", "application/json")}).status_code == 404
