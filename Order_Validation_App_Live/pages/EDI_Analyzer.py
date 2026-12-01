"""EDI 850 Analyzer — upload an X12 850 and read it segment by segment.

For every segment it shows its position in the file and in its transaction, whether the segment is required or
optional, which loop or line it belongs to, and then, element by element, what is required, what is optional and
what is wrong. It also checks the counts a valid file must carry (SE01, CTT01, GE01, IEA01).

The Template tab is the reference layout (Element ID, Name, Usage, Type, Length, Description for every segment of the
850). It works without a file, and with one it adds the values found in it. It can be downloaded as Excel.

All the logic is in edi_analyzer.py. Nothing is sent anywhere: the file is read in memory and not saved.
"""

import io
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

# theme.py and edi_analyzer.py live in the project root, one level above pages/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import edi_analyzer as ea  # noqa: E402
import edi_850_definitions as defs  # noqa: E402
import edi_template_xlsx as tpl  # noqa: E402
import status_ui as sui  # noqa: E402
from theme import apply_theme  # noqa: E402

st.set_page_config(page_title="EDI 850 Analyzer · Rubrik", page_icon="🔬", layout="wide")
apply_theme("edianalyzer")

st.title("EDI 850 Analyzer")
st.caption(
    "Upload an X12 850 purchase order. Every segment is read in order: its position, whether it is required or "
    "optional, and each element inside it. The file is read in memory only and is not saved."
)

upload = st.file_uploader(
    "X12 850 file", type=None, key="edi_analyzer_file",
    help="Any file name. The file must start with an ISA header; the separators are read from it.",
)
pasted = st.text_area("…or paste the EDI text", height=110, key="edi_analyzer_text",
                      placeholder="ISA*00*          *00*          *ZZ*SENDER ...")

# The EDI Distributors page has an "EDI Analyzer" button. It stores the EDI it just generated in this browser's
# localStorage ("ov_edi_analyzer_handoff") and opens this page. Python cannot read localStorage, so this small script
# does: it takes the text, deletes it from storage at once (it is read once and not left behind), types it into the
# paste box above and fires an input event so Streamlit sees it. With no hand-off, or a stale or unreadable one, it does
# nothing and the page works exactly as before. Nothing is sent anywhere.
components.html(
    """
<script>
  (function () {
    var KEY = "ov_edi_analyzer_handoff", MAX_AGE_MS = 10 * 60 * 1000, host, raw;
    try { host = window.parent; host.document; raw = window.localStorage.getItem(KEY); } catch (e) { return; }
    if (!raw) { return; }
    try { window.localStorage.removeItem(KEY); } catch (e) { /* storage blocked: nothing more to do */ }
    var data;
    try { data = JSON.parse(raw); } catch (e) { return; }
    if (!data || typeof data.text !== "string" || !data.text.trim()) { return; }
    if (typeof data.at === "number" && Date.now() - data.at > MAX_AGE_MS) { return; }   // an old, forgotten hand-off
    var tries = 0;
    (function fill() {
      var box = host.document.querySelector('.st-key-edi_analyzer_text textarea');
      if (!box) { if (++tries < 40) { setTimeout(fill, 150); } return; }
      var setter = Object.getOwnPropertyDescriptor(host.HTMLTextAreaElement.prototype, "value").set;
      setter.call(box, data.text);
      box.dispatchEvent(new host.Event("input", { bubbles: true }));
      // Streamlit commits a text area's value when it loses focus (or on Ctrl+Enter), so blur it.
      box.focus(); box.blur();
    })();
  })();
</script>
""",
    height=0,
)

# The analyzer's own result words, shown with the same labels and colours as the other validators (status_ui.py).
RESULT_ICON = {"OK": sui.LABEL[sui.PASS], "WARNING": sui.LABEL[sui.WARN], "ERROR": sui.LABEL[sui.FAIL]}


def _whole(df: pd.DataFrame, *cols: str) -> pd.DataFrame:
    """Position columns as whole numbers that may be blank (plain float would show 3.0 and 12.0)."""
    for col in cols:
        if col in df:
            df[col] = df[col].astype("Int64")
    return df


def render_template(analysis_or_none, key: str) -> None:
    """The template tab: the reference layout, optionally filled with the values found in a file."""
    loaded = analysis_or_none is not None
    st.caption(
        "The layout of the team's EDI 850 template: for every segment its purpose and an example, then each element with "
        "its usage (M mandatory, O optional, C conditional), type and length. "
        + ("The last two columns show what this file carries for each element, taken from the first time the segment appears. "
           if loaded else "Upload a file above to fill in the values it carries. ")
        + "Usage is the X12 004010 standard, plus a note where the Rubrik /pov_EDI check reads the element. "
        "A trading partner's guide can make an optional element mandatory."
    )
    pick = st.multiselect("Segments", defs.TEMPLATE_ORDER, placeholder="All 25 segments", key=f"{key}_segments")
    segments = pick or None
    rows = ea.template_table(analysis_or_none, segments=segments)
    scope = f"{len(pick)} segment(s)" if pick else "all 25 segments"

    # Downloads sit above the table so they are seen without scrolling. They follow the Segments filter.
    st.markdown(f"**Download the template** ({scope})")
    cols = st.columns(3 if loaded else 2)
    cols[0].download_button(
        "⬇ Blank template (Excel)", tpl.build_bytes(None, segments=segments), file_name="edi_850_template.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_xlsx_blank", width="stretch",
        help="The reference layout with no values: yellow header, a cyan row per segment, one row per element.",
    )
    if loaded:
        cols[1].download_button(
            "⬇ With this file's values (Excel)", tpl.build_bytes(analysis_or_none, segments=segments),
            file_name="edi_850_template_filled.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_xlsx_filled", width="stretch",
            help="The same layout with a Value in file and a Status column for the uploaded file.",
        )
    cols[-1].download_button(
        "⬇ Table as CSV", pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
        file_name="edi_850_template_filled.csv" if loaded else "edi_850_template.csv", mime="text/csv",
        key=f"{key}_csv", width="stretch",
        help="The table below as plain rows (segment titles are one row each). Opens in Excel or Google Sheets.",
    )

    st.caption(f"{len(rows)} rows")
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, height=520)

    shown = pick or defs.TEMPLATE_ORDER
    with st.expander("Purpose, syntax rules and example of each segment shown", expanded=bool(pick) and len(pick) <= 3):
        for sid in shown:
            d = defs.DEFINITIONS[sid]
            st.markdown(f"**{sid} - {d['name']}**  \nPurpose: {d['purpose']}")
            if d["rules"]:
                st.markdown("Syntax rules: " + "; ".join(f"`{r}` {ea._rule_text(sid, r)}" for r in d["rules"]))
            example = d["example"]
            if loaded:
                found = next((x for x in analysis_or_none.segments if x.seg_id == sid), None)
                example = found.raw if found else "(not in this file) " + d["example"]
            st.code(example, language="text")


raw = None
source = ""
if upload is not None:
    raw, source = upload.getvalue(), upload.name
elif pasted.strip():
    raw, source = pasted.strip(), "pasted text"

if raw is None:
    with st.expander("How to read the results", expanded=False):
        st.markdown(
            "- **File pos** is the segment's place in the whole file. **Tx pos** is its place inside its `ST … SE` "
            "order, which is what `SE01` counts.\n"
            "- **Required / Optional** for a segment, and **Required / Optional / Conditional** for each element, come from "
            "the X12 004010 850. A trading partner's guide can differ, so check the **Template** tab.\n"
            "- A file with several `ST … SE` orders is split into one section per order.\n"
            "- Separators are read from the ISA header, so `~` / `{` files work as well as `*` / `~`."
        )
    (only_template,) = st.tabs(["📑 Template"])
    with only_template:
        render_template(None, "edi_tpl_blank")
    st.stop()

analysis = ea.analyze(raw)

if not analysis.ok_to_read:
    st.error(f"Cannot read **{source}**: {analysis.fatal}")
    st.stop()

stats = ea.summary(analysis)
issues = analysis.all_issues()

# ── Headline numbers ──────────────────────────────────────────────────────────
# The same Total / Passed / Failed strip as Order Validation. Failed and Warnings are the analyzer's own error and
# warning counts. Some errors belong to the file as a whole (an SE01 count that is off, a missing BEG), not to one
# segment, so Passed is the segments with no problem of their own and the two do not have to add up to Total.
_clean_segments = sum(1 for s in analysis.segments if s.worst == "OK")
st.markdown(
    sui.summary_strip_html(
        stats["segments"], _clean_segments, stats["errors"], warned=stats["warnings"],
        total_label="Segments read", failed_label="Errors", warned_label="Warnings", passed_label="Segments OK",
    ),
    unsafe_allow_html=True,
)
c1, c2, c3 = st.columns(3)
c1.metric("Segments", stats["segments"])
c2.metric("Orders (ST…SE)", stats["transactions"])
c3.metric("Line items (PO1)", stats["lines"])

seps = (f"element separator `{analysis.element_sep}`, sub-element `{analysis.sub_sep}`, "
        f"segment terminator `{analysis.segment_term}`")
if stats["errors"] == 0 and stats["warnings"] == 0:
    st.success(f"**{source}**: no problems found. Separators: {seps}.")
elif stats["errors"] == 0:
    st.warning(f"**{source}**: no errors, {stats['warnings']} warning(s). Separators: {seps}.")
else:
    st.error(f"**{source}**: {stats['errors']} error(s), {stats['warnings']} warning(s). Separators: {seps}.")

tab_lines, tab_detail, tab_struct, tab_issues, tab_template, tab_rules = st.tabs(
    ["📋 Line by line", "🔬 Segment detail", "🧱 Structure & counts", f"⚠️ Issues ({len(issues)})", "📑 Template", "📖 Rules reference"]
)


# ── Line by line ──────────────────────────────────────────────────────────────
with tab_lines:
    rows = ea.segment_table(analysis)
    df = _whole(pd.DataFrame(rows), "File pos", "Tx pos")
    df["Result"] = df["Result"].map(RESULT_ICON)

    f1, f2, f3 = st.columns([2, 2, 3])
    ids = sorted(df["Segment"].unique(), key=lambda x: (ea._RANK.get(x, 99), x))
    pick_ids = f1.multiselect("Segment", ids, placeholder="All segments")
    pick_req = f2.selectbox("Required?", ["All", "Required", "Optional"])
    only_problems = f3.checkbox("Only segments with problems", value=False)

    view = df
    if pick_ids:
        view = view[view["Segment"].isin(pick_ids)]
    if pick_req != "All":
        view = view[view["Required"] == pick_req]
    if only_problems:
        view = view[view["Result"] != RESULT_ICON["OK"]]

    st.caption(f"{len(view)} of {len(df)} segments")
    st.dataframe(
        sui.tint_rows(view, "Result"), width='stretch', hide_index=True, height=560,
        column_config={
            "File pos": st.column_config.NumberColumn(width="small", help="Position in the whole file"),
            "Tx pos": st.column_config.NumberColumn(width="small", help="Position inside its ST..SE order (what SE01 counts)"),
            "Segment": st.column_config.TextColumn(width="small"),
            "Required": st.column_config.TextColumn(width="small", help="Whether the X12 850 requires this segment"),
            "Elements": st.column_config.NumberColumn(width="small", help="Elements that have a value"),
            "Result": st.column_config.TextColumn(width="small"),
        },
    )


# ── Segment detail ────────────────────────────────────────────────────────────
with tab_detail:
    options = {
        f"#{s.position}  {s.seg_id}  ·  {s.name}" + ("" if s.worst == "OK" else f"   [{s.worst.lower()}]"): s
        for s in analysis.segments
    }
    labels = list(options)
    choice = st.selectbox("Pick a segment", labels, key="edi_pick_segment")
    seg = options[choice]

    a1, a2, a3, a4 = st.columns(4)
    a1.metric("File position", seg.position)
    a2.metric("Position in order", seg.tx_position or "—")
    a3.metric("Segment is", "Required" if seg.requirement == "M" else "Optional")
    a4.metric("Section", seg.loop)

    st.markdown(f"**{seg.name}**" + (f" — {seg.detail}" if seg.detail else ""))
    st.code(seg.raw, language="text")
    for issue in seg.issues:
        (st.error if issue["level"] == "ERROR" else st.warning)(issue["message"])

    edf = pd.DataFrame(ea.element_table(seg))
    if len(edf):
        st.dataframe(edf, width='stretch', hide_index=True)
        mandatory = edf[edf["Required"] == "Required"]
        optional = edf[edf["Required"] == "Optional"]
        st.caption(
            f"{len(mandatory)} required element(s), {len(optional)} optional, "
            f"{len(edf[edf['Required'] == 'Conditional'])} conditional. "
            "Conditional means it depends on another element in the same segment."
        )
    else:
        st.info("This segment has no elements.")


# ── Structure & counts ────────────────────────────────────────────────────────
with tab_struct:
    st.markdown("##### Segment counts")
    counts = pd.DataFrame(
        [{"Segment": k, "Name": ea.SEGMENT_RULES.get(k, ("(not in the 850 definition used here)",))[0], "Count": v,
          "Required": "Required" if ea.SEGMENT_RULES.get(k, (0, 0, "O"))[2] == "M" else "Optional"}
         for k, v in stats["segment_counts"].items()]
    )
    st.dataframe(counts, width='stretch', hide_index=True)

    st.markdown("##### Orders in this file")
    for n, tx in enumerate(analysis.transactions, start=1):
        with st.container(border=True):
            st.markdown(f"**Order {n}** — ST02 `{tx.control_number}` · PO `{tx.po_number or '—'}` · dated {tx.po_date or '—'}")
            t1, t2, t3 = st.columns(3)
            t1.metric("Segments, ST to SE", tx.actual_count, help="What SE01 must equal")
            t2.metric("SE01 says", tx.declared_count if tx.declared_count is not None else "—",
                      delta="matches" if tx.declared_count == tx.actual_count else "does not match",
                      delta_color="normal" if tx.declared_count == tx.actual_count else "inverse")
            t3.metric("Line items (PO1)", tx.actual_lines,
                      delta=(f"CTT01 says {tx.declared_lines}" if tx.declared_lines is not None else "no CTT"),
                      delta_color="off" if tx.declared_lines is None else ("normal" if tx.declared_lines == tx.actual_lines else "inverse"))
            for issue in tx.issues:
                (st.error if issue["level"] == "ERROR" else st.warning)(issue["message"])

            # parties and lines, each with its place in the order
            parties = [s for s in tx.segments if s.seg_id == "N1"]
            if parties:
                st.markdown("Parties (N1 loops)")
                st.dataframe(pd.DataFrame([{
                    "Tx pos": s.tx_position, "Qualifier": s.values[0] if s.values else "",
                    "Party": ea.PARTY_CODES.get(s.values[0] if s.values else "", ""), "Name": s.values[1] if len(s.values) > 1 else "",
                    "ID": s.values[3] if len(s.values) > 3 else "",
                } for s in parties]), width='stretch', hide_index=True)
            lines = [s for s in tx.segments if s.seg_id == "PO1"]
            if lines:
                st.markdown("Line items (PO1)")
                line_df = pd.DataFrame([{
                    "Tx pos": s.tx_position, "Line": s.values[0] if s.values else "", "Qty": s.values[1] if len(s.values) > 1 else "",
                    "UoM": s.values[2] if len(s.values) > 2 else "", "Unit price": s.values[3] if len(s.values) > 3 else "",
                    "Product": s.detail.split(", ", 1)[1] if ", " in s.detail else "",
                    "Result": RESULT_ICON[s.worst],
                } for s in lines])
                st.dataframe(sui.tint_rows(line_df, "Result"), width='stretch', hide_index=True)

    env = [i for i in analysis.envelope_issues]
    if env:
        st.markdown("##### Envelope (ISA / GS / GE / IEA)")
        for issue in env:
            (st.error if issue["level"] == "ERROR" else st.warning)(issue["message"])


# ── Issues ────────────────────────────────────────────────────────────────────
with tab_issues:
    if not issues:
        st.success("No issues found.")
    else:
        idf = pd.DataFrame([{
            "Level": RESULT_ICON[i["level"]], "File pos": i["position"] or None, "Segment": i["segment"], "Problem": i["message"],
            "_order": 0 if i["level"] == "ERROR" else 1,
        } for i in issues]).sort_values(by=["_order", "File pos"], na_position="last").drop(columns="_order")
        idf = _whole(idf, "File pos")
        st.dataframe(sui.tint_rows(idf, "Level"), width='stretch', hide_index=True)


# ── Template (filled with this file) ──────────────────────────────────────────
with tab_template:
    render_template(analysis, "edi_tpl_filled")


# ── Rules reference ───────────────────────────────────────────────────────────
with tab_rules:
    st.caption(
        "The rules this page checks against: the X12 004010 850 as published, plus the fields the Rubrik "
        "/pov_EDI check reads. A trading partner's implementation guide can make an optional element required, "
        "so treat \"Required\" as required by the standard. The data is in edi_850_definitions.py."
    )
    st.dataframe(pd.DataFrame(ea.rules_reference()), width='stretch', hide_index=True)
    st.info("Every element of every segment (usage, type, length, description) is in the **Template** tab.")


# ── Export ────────────────────────────────────────────────────────────────────
def _to_excel() -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        _whole(pd.DataFrame(ea.segment_table(analysis)), "File pos", "Tx pos").to_excel(xl, sheet_name="Segments", index=False)
        pd.DataFrame([{"Segment": s.seg_id, "File pos": s.position, "Tx pos": s.tx_position, **row}
                      for s in analysis.segments for row in ea.element_table(s)]).to_excel(xl, sheet_name="Elements", index=False)
        pd.DataFrame([{"Level": i["level"], "File pos": i["position"] or None, "Segment": i["segment"], "Problem": i["message"]}
                      for i in issues] or [{"Level": "", "File pos": None, "Segment": "", "Problem": "No issues"}]).to_excel(xl, sheet_name="Issues", index=False)
        pd.DataFrame(ea.rules_reference()).to_excel(xl, sheet_name="Rules", index=False)
        for ws in xl.book.worksheets:
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(width + 2, 70)
            ws.freeze_panes = "A2"
    return buf.getvalue()


st.download_button("⬇ Download analysis (Excel)", _to_excel(), file_name="edi_850_analysis.xlsx",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="edi_analysis_xlsx")
