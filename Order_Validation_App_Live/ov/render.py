"""Presentation helpers for the Order Validation page: coloured tables and the copy-failure buttons.

Moved out of pages/Order_Validation.py unchanged. They take their data as arguments and keep no state of their own,
so they can be read and tested apart from the 3,900-line validation block that calls them.
"""

import pandas as pd
import streamlit as st

from status_ui import kind_of, row_colors


def render_table(df: pd.DataFrame):
    status_cols = [c for c in df.columns if "Status" in c]

    def row_style(row):
        combined = " ".join(str(row[c]) for c in status_cols if c in row.index)
        return row_colors(kind_of(combined))

    headers = "".join(
        f'<th style="padding:8px 12px; background:#0a1628; color:#a8d4f0; font-size:0.75rem;'
        f' text-transform:uppercase; letter-spacing:0.5px; white-space:nowrap;">{col}</th>'
        for col in df.columns
    )
    body_rows = []
    for _, row in df.iterrows():
        bg, fg = row_style(row)
        cells = "".join(
            f'<td style="padding:7px 12px; border-bottom:1px solid rgba(255,255,255,0.07); color:{fg}; font-size:0.84rem;">{row[col]}</td>'
            for col in df.columns
        )
        body_rows.append(f'<tr style="background:{bg};">{cells}</tr>')

    st.markdown(
        '<div style="overflow-x:auto; border-radius:8px; box-shadow:0 4px 16px rgba(0,0,0,0.3); margin-bottom:1rem; background:#0d1b2a;">'
        '<table style="width:100%; border-collapse:collapse; font-family:Inter,sans-serif;">'
        f'<thead><tr>{headers}</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody>'
        '</table></div>',
        unsafe_allow_html=True,
    )


def render_oi_rows(rows):
    _collapsible = ("Product Name Match", "Payment Options Match", "Subscription Term Match", "Support Start Date", "Support End Date", "UnitPrice × Quantity", "SerialNumber vs Quantity", "Segment Label", "Quarter", "Upgraded From", "MSP Pay Go Fulfillment")
    pn_rows    = [r for r in rows if r["Validation"].startswith("Product Name Match")]
    po_rows    = [r for r in rows if r["Validation"].startswith("Payment Options Match")]
    st_rows    = [r for r in rows if r["Validation"].startswith("Subscription Term Match")]
    ss_rows    = [r for r in rows if r["Validation"].startswith("Support Start Date")]
    se_rows    = [r for r in rows if r["Validation"].startswith("Support End Date")]
    tp_rows    = [r for r in rows if r["Validation"].startswith("UnitPrice × Quantity")]
    sn_rows    = [r for r in rows if r["Validation"].startswith("SerialNumber vs Quantity")]
    sl_rows    = [r for r in rows if r["Validation"].startswith("Segment Label")]
    qtr_rows   = [r for r in rows if r["Validation"].startswith("Quarter")]
    uf_rows    = [r for r in rows if r["Validation"].startswith("Upgraded From")]
    pg_rows    = [r for r in rows if r["Validation"].startswith("MSP Pay Go Fulfillment")]
    other_rows = [r for r in rows if not r["Validation"].startswith(_collapsible)]

    if other_rows:
        render_table(pd.DataFrame(other_rows))

    if pn_rows:
        pn_pass = sum(1 for r in pn_rows if "✅" in r["Status"])
        pn_fail = sum(1 for r in pn_rows if "❌" in r["Status"])
        badge = (f" · ✅ {pn_pass} passed" if pn_pass else "") + (f" · ❌ {pn_fail} failed" if pn_fail else "")
        with st.expander(f"Product Name Match — {len(pn_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(pn_rows))

    if po_rows:
        po_pass = sum(1 for r in po_rows if "✅" in r["Status"])
        po_fail = sum(1 for r in po_rows if "❌" in r["Status"])
        badge = (f" · ✅ {po_pass} passed" if po_pass else "") + (f" · ❌ {po_fail} failed" if po_fail else "")
        with st.expander(f"Payment Options Match — {len(po_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(po_rows))

    if st_rows:
        st_pass = sum(1 for r in st_rows if "✅" in r["Status"])
        st_fail = sum(1 for r in st_rows if "❌" in r["Status"])
        badge = (f" · ✅ {st_pass} passed" if st_pass else "") + (f" · ❌ {st_fail} failed" if st_fail else "")
        with st.expander(f"Subscription Term Match — {len(st_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(st_rows))

    if sl_rows:
        sl_pass = sum(1 for r in sl_rows if "✅" in r["Status"])
        sl_fail = sum(1 for r in sl_rows if "❌" in r["Status"])
        badge = (f" · ✅ {sl_pass} passed" if sl_pass else "") + (f" · ❌ {sl_fail} failed" if sl_fail else "")
        with st.expander(f"Segment Label — {len(sl_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(sl_rows))

    if qtr_rows:
        qtr_pass = sum(1 for r in qtr_rows if "✅" in r["Status"])
        qtr_fail = sum(1 for r in qtr_rows if "❌" in r["Status"])
        badge = (f" · ✅ {qtr_pass} passed" if qtr_pass else "") + (f" · ❌ {qtr_fail} failed" if qtr_fail else "")
        with st.expander(f"Quarter — {len(qtr_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(qtr_rows))

    if ss_rows:
        ss_pass = sum(1 for r in ss_rows if "✅" in r["Status"])
        ss_fail = sum(1 for r in ss_rows if "❌" in r["Status"])
        badge = (f" · ✅ {ss_pass} passed" if ss_pass else "") + (f" · ❌ {ss_fail} failed" if ss_fail else "")
        with st.expander(f"Support Start Date — {len(ss_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(ss_rows))

    if se_rows:
        se_pass = sum(1 for r in se_rows if "✅" in r["Status"])
        se_fail = sum(1 for r in se_rows if "❌" in r["Status"])
        badge = (f" · ✅ {se_pass} passed" if se_pass else "") + (f" · ❌ {se_fail} failed" if se_fail else "")
        with st.expander(f"Support End Date — {len(se_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(se_rows))

    if tp_rows:
        tp_pass = sum(1 for r in tp_rows if "✅" in r["Status"])
        tp_fail = sum(1 for r in tp_rows if "❌" in r["Status"])
        badge = (f" · ✅ {tp_pass} passed" if tp_pass else "") + (f" · ❌ {tp_fail} failed" if tp_fail else "")
        with st.expander(f"UnitPrice × Quantity = TotalPrice — {len(tp_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(tp_rows))

    if sn_rows:
        sn_pass = sum(1 for r in sn_rows if "✅" in r["Status"])
        sn_fail = sum(1 for r in sn_rows if "❌" in r["Status"])
        badge = (f" · ✅ {sn_pass} passed" if sn_pass else "") + (f" · ❌ {sn_fail} failed" if sn_fail else "")
        with st.expander(f"SerialNumber vs Quantity — {len(sn_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(sn_rows))

    if uf_rows:
        uf_pass = sum(1 for r in uf_rows if "✅" in r["Status"])
        uf_fail = sum(1 for r in uf_rows if "❌" in r["Status"])
        badge = (f" · ✅ {uf_pass} passed" if uf_pass else "") + (f" · ❌ {uf_fail} failed" if uf_fail else "")
        with st.expander(f"Upgraded From (Replaced From) — {len(uf_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(uf_rows))

    if pg_rows:
        pg_pass = sum(1 for r in pg_rows if "✅" in r["Status"])
        pg_fail = sum(1 for r in pg_rows if "❌" in r["Status"])
        badge = (f" · ✅ {pg_pass} passed" if pg_pass else "") + (f" · ❌ {pg_fail} failed" if pg_fail else "")
        with st.expander(f"MSP Pay Go Fulfillment — {len(pg_rows)} line item(s){badge}", expanded=False):
            render_table(pd.DataFrame(pg_rows))


def render_ent_rows(rows):
    _groups = [
        ("SubType",           "SubType"),
        ("Product",           "Product"),
        ("Base Product",      "Base Product"),
        ("Subscription Term", "Subscription Term"),
        ("Quantity",          "Quantity"),
        ("MFG Ent SubType",       "MFG Ent SubType"),
        ("MFG Ent BaseProductName", "MFG Ent BaseProductName"),
    ]
    for prefix, label in _groups:
        grp = [r for r in rows if r["Validation"].startswith(prefix)]
        if not grp:
            continue
        grp_pass = sum(1 for r in grp if "✅" in r["Status"])
        grp_fail = sum(1 for r in grp if "❌" in r["Status"])
        badge = (f" · ✅ {grp_pass} passed" if grp_pass else "") + (f" · ❌ {grp_fail} failed" if grp_fail else "")
        with st.expander(f"{label} — {len(grp)} entitlement(s){badge}", expanded=False):
            render_table(pd.DataFrame(grp))


def render_linked_asset_rows(rows):
    _groups = [
        ("Asset Presence",             "Asset Presence"),
        ("Order Product Presence",     "Order Product Presence"),
        ("Entitlement Type",           "Entitlement Type"),
        ("Contract Line Item Match",   "Contract Line Item Match"),
        ("Type Sub-Type",              "Type Sub-Type"),
        ("RequiredByLineItem Sync",    "RequiredByLineItem Sync"),
        ("Renewal Category",           "Renewal Category"),
        ("Status",                     "Status"),
    ]
    for prefix, label in _groups:
        grp = [r for r in rows if r["Validation"].startswith(prefix)]
        if not grp:
            continue
        grp_pass = sum(1 for r in grp if "✅" in r["Status"])
        grp_fail = sum(1 for r in grp if "❌" in r["Status"])
        badge = (f" · ✅ {grp_pass} passed" if grp_pass else "") + (f" · ❌ {grp_fail} failed" if grp_fail else "")
        with st.expander(f"{label} — {len(grp)} record(s){badge}", expanded=False):
            render_table(pd.DataFrame(grp))


def render_contract_lineitem_rows(rows):
    _groups = [
        ("Order Product Link",    "Order Product Link"),
        ("Service Contract Link", "Service Contract Link"),
        ("Quantity Match",        "Quantity Match"),
        ("Product Match",         "Product Match"),
        ("Start Date Match",      "Start Date Match"),
        ("End Date Match",        "End Date Match"),
        ("TPH Fields Sync",             "TPH Fields Sync"),
        ("POT Parent Source Match",     "POT Parent Source Match"),
        ("POT Parent List Price Match", "POT Parent List Price Match"),
        ("AMER FED Exception Match",    "AMER FED Exception Match"),
        ("Max Commit Consistency",      "Max Commit Consistency"),
        ("Resync Flag",                 "Resync Flag"),
    ]
    for prefix, label in _groups:
        grp = [r for r in rows if r["Validation"].startswith(prefix)]
        if not grp:
            continue
        grp_pass = sum(1 for r in grp if "✅" in r["Status"])
        grp_fail = sum(1 for r in grp if "❌" in r["Status"])
        badge = (f" · ✅ {grp_pass} passed" if grp_pass else "") + (f" · ❌ {grp_fail} failed" if grp_fail else "")
        with st.expander(f"{label} — {len(grp)} lineitem(s){badge}", expanded=False):
            render_table(pd.DataFrame(grp))


def render_quote_line_rows(rows):
    _groups = [
        ("Term-Price Consistency",    "Term-Price Consistency (Fixed Price)"),
        ("Additional Discount Formula", "Additional Discount Formula"),
        ("Net vs Regular Price Sanity", "Net vs Regular Price Sanity"),
        ("Discount % Consistency",      "Discount % Consistency"),
    ]
    for prefix, label in _groups:
        grp = [r for r in rows if r["Validation"].startswith(prefix)]
        if not grp:
            continue
        grp_pass = sum(1 for r in grp if "✅" in r["Status"])
        grp_fail = sum(1 for r in grp if "❌" in r["Status"])
        badge = (f" · ✅ {grp_pass} passed" if grp_pass else "") + (f" · ❌ {grp_fail} failed" if grp_fail else "")
        with st.expander(f"{label} — {len(grp)} line(s){badge}", expanded=False):
            render_table(pd.DataFrame(grp))


def _copy_buttons_html(fail_rows: list):
    """Render all copy buttons for fail rows in one HTML block."""
    btns = ""
    for _row in fail_rows:
        txt = (
            f"{_row.get('Validation','')} | Expected: {_row.get('Expected','')} | Actual: {_row.get('Actual','')}"
        ).replace("'", "\\'").replace('"', '&quot;')
        btns += (
            f'<button onclick="navigator.clipboard.writeText(\'{txt}\')" '
            f'style="background:rgba(30,58,95,0.8);border:1px solid rgba(100,150,200,0.4);'
            f'color:#c8ddf0;padding:3px 12px;border-radius:5px;cursor:pointer;'
            f'font-size:0.76rem;margin:2px 4px;display:inline-block;" '
            f'title="Copy this failure">📋 {_row.get("Validation","")[:50]}</button>'
        )
    if btns:
        import streamlit.components.v1 as stc
        stc.html(f'<div style="margin-bottom:8px;">{btns}</div>', height=max(40, 34 * ((len(fail_rows) + 3) // 4)))
