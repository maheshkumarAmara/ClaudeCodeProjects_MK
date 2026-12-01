"""Checks for ov/render.py, the presentation helpers of the Order Validation page (moved out of the page unchanged).

Streamlit is replaced by a recorder, so this needs no browser and no Salesforce: each helper is given rows and the test
reads back what it would have drawn (the section headings with their pass/fail counts, the table rows and their colours).
Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_render.py"""

import re
import sys
import types

import pandas as pd

LOG = []


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _install_fake_streamlit():
    fake = types.ModuleType("streamlit")
    fake.markdown = lambda *a, **k: LOG.append(("markdown", a[0] if a else ""))
    fake.expander = lambda label, **k: (LOG.append(("expander", label)), _Ctx())[1]
    fake.session_state = {}
    comp = types.ModuleType("streamlit.components.v1")
    comp.html = lambda html, **k: LOG.append(("html", html, k))
    pkg = types.ModuleType("streamlit.components")
    pkg.v1 = comp
    fake.components = pkg
    sys.modules.update({"streamlit": fake, "streamlit.components": pkg, "streamlit.components.v1": comp})


_install_fake_streamlit()
import ov.render as r  # noqa: E402  (after the stand-in, so it binds to it)

GREEN, RED, BLUE = "rgba(0,184,148,0.15)", "rgba(214,48,49,0.18)", "rgba(9,132,227,0.12)"


def drawn(fn, *args):
    LOG.clear()
    fn(*args)
    return list(LOG)


def rows_for(prefixes):
    out = []
    for p in prefixes:
        out += [
            {"Validation": f"{p} (1)", "Expected": "A", "Actual": "A", "Status": "✅ PASS"},
            {"Validation": f"{p} (2)", "Expected": "A", "Actual": "B", "Status": "❌ FAIL — mismatch"},
            {"Validation": f"{p} (3)", "Expected": "-", "Actual": "-", "Status": "ℹ️ N/A"},
        ]
    return out


def backgrounds(markdown):
    return re.findall(r'<tr style="background:([^;]+);', markdown)


# ── render_table: one row per record, coloured by its status; a failure anywhere in the row wins ──────────────────────
log = drawn(r.render_table, pd.DataFrame([
    {"Validation": "a", "Status": "✅ PASS"},
    {"Validation": "b", "Status": "❌ FAIL"},
    {"Validation": "c", "Status": "ℹ️ N/A"},
    {"Validation": "d", "Status": "ℹ️ 12.5"},
]))
assert len(log) == 1 and log[0][0] == "markdown"
assert backgrounds(log[0][1]) == [GREEN, RED, BLUE, BLUE]
assert "<th" in log[0][1] and "Validation" in log[0][1] and "Status" in log[0][1]
# several Status columns are read together
two = drawn(r.render_table, pd.DataFrame([{"Status A": "✅ PASS", "Status B": "❌ FAIL"}]))
assert backgrounds(two[0][1]) == [RED]
assert drawn(r.render_table, pd.DataFrame(columns=["Validation", "Status"]))[0][1].count("<tr style=") == 0

# ── the grouped helpers: one section per validation prefix that has rows, headed by its pass/fail counts ───────────────
GROUPED = {
    "render_oi_rows": (r.render_oi_rows, ["Product Name Match", "Payment Options Match", "Subscription Term Match",
                                          "Support Start Date", "Support End Date", "UnitPrice × Quantity",
                                          "SerialNumber vs Quantity", "Segment Label", "Quarter", "Upgraded From",
                                          "MSP Pay Go Fulfillment"]),
    "render_ent_rows": (r.render_ent_rows, ["SubType", "Product", "Base Product", "Subscription Term", "Quantity",
                                            "MFG Ent SubType", "MFG Ent BaseProductName"]),
    "render_linked_asset_rows": (r.render_linked_asset_rows, ["Asset Presence", "Order Product Presence",
                                                              "Entitlement Type", "Contract Line Item Match",
                                                              "Type Sub-Type", "RequiredByLineItem Sync",
                                                              "Renewal Category", "Status"]),
    "render_contract_lineitem_rows": (r.render_contract_lineitem_rows, ["Order Product Link", "Service Contract Link",
                                                                         "Quantity Match", "Product Match",
                                                                         "Start Date Match", "End Date Match"]),
    "render_quote_line_rows": (r.render_quote_line_rows, ["Term-Price Consistency", "Additional Discount Formula",
                                                           "Net vs Regular Price Sanity", "Discount % Consistency"]),
}
for name, (fn, prefixes) in GROUPED.items():
    log = drawn(fn, rows_for(prefixes))
    sections = [e[1] for e in log if e[0] == "expander"]
    tables = [e[1] for e in log if e[0] == "markdown"]
    # exactly one section per validation group: a group that silently vanishes is the failure a bad move would cause
    assert len(sections) == len(prefixes), f"{name}: expected {len(prefixes)} sections, got {len(sections)}: {sections}"
    # Each helper shows its groups in its own fixed order, not the order the rows arrived in, so compare as a set.
    # (The quote-line group is shown as "Term-Price Consistency (Fixed Price)".)
    headings = sorted(section.split(" — ")[0] for section in sections)
    assert len(set(headings)) == len(headings), f"{name}: a group is shown twice: {headings}"
    for prefix in prefixes:
        assert any(h.startswith(prefix) for h in headings), f"{name}: no section for {prefix!r}, got {headings}"
    for section in sections:
        assert "✅ 1 passed" in section and "❌ 1 failed" in section, f"{name}: {section!r}"
    assert tables, f"{name} drew no table"
    for t in tables:
        assert backgrounds(t) in ([GREEN, RED, BLUE],), f"{name}: rows were {backgrounds(t)}"
    assert drawn(fn, []) == [], f"{name} should draw nothing for no rows"

# render_oi_rows also shows the rows that belong to no collapsible group, straight away (not in a section)
log = drawn(r.render_oi_rows, [{"Validation": "Order Type", "Expected": "A", "Actual": "A", "Status": "✅ PASS"}])
assert [e[0] for e in log] == ["markdown"] and backgrounds(log[0][1]) == [GREEN]

# a group is only shown when it has rows; the headings carry the counts, and the section is collapsed by default
log = drawn(r.render_ent_rows, [{"Validation": "SubType (1)", "Expected": "A", "Actual": "A", "Status": "✅ PASS"}])
assert [e[1] for e in log if e[0] == "expander"] == ["SubType — 1 entitlement(s) · ✅ 1 passed"]

# ── the copy buttons: one button per failure, text escaped so it cannot break out of the attribute or the page ─────────
fails = [{"Validation": "Odd 'quote' \"x\"", "Expected": "<b>", "Actual": "&"}, {"Validation": "B" * 80, "Expected": "1", "Actual": "2"}]
log = drawn(r._copy_buttons_html, fails)
assert len(log) == 1 and log[0][0] == "html"
html, opts = log[0][1], log[0][2]
assert html.count("<button") == 2
assert "\\'quote\\'" in html and "&quot;x&quot;" in html, "quotes must be escaped inside the onclick text"
# The visible label is cut to 50 characters, but what is copied to the clipboard keeps the whole name.
labels = re.findall(r'title="Copy this failure">📋 ([^<]*)</button>', html)
assert [len(x) for x in labels] == [len("Odd 'quote' \"x\""), 50], labels
copied = re.findall(r"writeText\('((?:[^'\\]|\\.)*)'\)", html)
assert copied[1].startswith("B" * 80 + " | Expected: 1 | Actual: 2"), "the copied text must not be cut"
assert opts["height"] == 40
assert drawn(r._copy_buttons_html, []) == [], "no failures, no buttons"
assert drawn(r._copy_buttons_html, [{"Validation": "x"}])[0][2]["height"] == 40
# the block grows by one button row (34px) for every four failures, so a long list is not clipped
many = [{"Validation": f"v{i}", "Expected": "1", "Actual": "2"} for i in range(20)]
assert drawn(r._copy_buttons_html, many)[0][2]["height"] == 34 * 5
assert drawn(r._copy_buttons_html, many[:9])[0][2]["height"] == 34 * 3

print("render: all checks passed")
