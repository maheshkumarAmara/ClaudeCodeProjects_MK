"""One status pattern for the validators: the same four kinds, colours and summary strip on every page.

  pass  ✅  green   the check matched
  fail  ❌  red     the check did not match
  warn  ⚠️  amber   worth a look, not a failure
  info  ℹ️  blue    N/A, or reference only

Order Validation and the EDI 850 Analyzer both use this module, so a green row, a red row and the
Total / Passed / Failed strip look the same wherever a person meets them. Nothing here reads data or decides
a result: it only turns a status that a validator already produced into colours and markup.

Pure Python (no Streamlit import), so it can be tested on its own.
"""

import textwrap

PASS, FAIL, WARN, INFO = "pass", "fail", "warn", "info"

# Strip tiles and accents. These are the colours Order Validation already used.
ACCENT = {PASS: "#00b894", FAIL: "#d63031", WARN: "#fdcb6e", INFO: "#0984e3"}

# Table rows on the dark pages: (row background, text colour).
ROW_COLORS = {
    FAIL: ("rgba(214,48,49,0.18)", "#ffaaaa"),
    PASS: ("rgba(0,184,148,0.15)", "#7eecd0"),
    WARN: ("rgba(253,203,110,0.16)", "#fdd98a"),
    INFO: ("rgba(9,132,227,0.12)", "#90c8f0"),
}

# Row colours for st.dataframe, whose grid is drawn on a light background: the same four hues as above, with dark
# text so it stays readable. (ROW_COLORS has light text for Order Validation's own dark HTML table.)
GRID_COLORS = {
    FAIL: ("rgba(214,48,49,0.16)", "#8a1f1f"),
    PASS: ("rgba(0,184,148,0.16)", "#0b5d4b"),
    WARN: ("rgba(253,203,110,0.30)", "#7a5200"),
    INFO: ("rgba(9,132,227,0.12)", "#0a4a85"),
}

# Text shown for a status in a table cell.
LABEL = {PASS: "✅ PASS", FAIL: "❌ FAIL", WARN: "⚠️ WARNING", INFO: "ℹ️ N/A"}


def kind_of(text) -> str:
    """The kind a status text stands for. A failure wins, then a pass, then a warning, else info."""
    s = str(text)
    if "❌" in s:
        return FAIL
    if "✅" in s:
        return PASS
    if "⚠️" in s:
        return WARN
    return INFO


def row_colors(kind: str) -> tuple:
    """(background, text colour) for a table row of this kind."""
    return ROW_COLORS[kind]


def _tile(label: str, value, border: str, color: str) -> str:
    return (
        f'<div style="flex:1; background:#fff; border-radius:10px; padding:1rem 1.2rem;\n'
        f'            box-shadow:0 2px 8px rgba(0,0,0,0.07); border-left:4px solid {border};">\n'
        f'    <div style="font-size:0.75rem; color:#5a6a7a; font-weight:600; text-transform:uppercase; '
        f'letter-spacing:0.5px;">{label}</div>\n'
        f'    <div style="font-size:2rem; font-weight:700; color:{color};">{value}</div>\n'
        f'</div>'
    )


def summary_strip_html(total, passed, failed, info=None, warned=None, info_label="Info",
                       total_label="Total Checks", passed_label="Passed", failed_label="Failed",
                       warned_label="Warnings") -> str:
    """The Total / Passed / Failed (/ Warnings) (/ Info) strip shown above a validator's results.

    `info` and `warned` are optional: leave one as None and its tile is not drawn. The label of the info tile
    is "Info" by default; Booking checks call it "Info/NA". The other labels say what is being counted, for a
    validator whose unit is not a "check" (the EDI Analyzer counts segments and issues). Each tile keeps its
    icon, so the colours and symbols are the same everywhere.
    """
    tiles = [
        _tile(total_label, total, "#0f3460", "#1a1a2e"),
        _tile(f"{passed_label} ✅", passed, ACCENT[PASS], ACCENT[PASS]),
    ]
    if warned is not None:
        tiles.append(_tile(f"{warned_label} ⚠️", warned, ACCENT[WARN], "#b7791f"))
    tiles.append(_tile(f"{failed_label} ❌", failed, ACCENT[FAIL], ACCENT[FAIL]))
    if info is not None:
        tiles.append(_tile(f"{info_label} ℹ️", info, ACCENT[INFO], ACCENT[INFO]))
    body = textwrap.indent("\n".join(tiles), "    ")
    return f'<div style="display:flex; gap:1rem; margin-bottom:1.2rem;">\n{body}\n</div>'


def tint_rows(df, column: str):
    """`df` with each row coloured by the status text in `column`, as a pandas Styler.

    The same four hues as the HTML tables on Order Validation, with dark text for st.dataframe's light grid.

    pandas' Styler needs a recent jinja2 (pandas 3 asks for 3.1.5 or newer). If the installed one is too old,
    or missing, the plain DataFrame is returned: the table still shows, with the status icons but no row colour,
    instead of the page failing.
    """
    def paint(row):
        bg, fg = GRID_COLORS[kind_of(row[column])]
        return [f"background-color: {bg}; color: {fg}"] * len(row)

    try:
        return df.style.apply(paint, axis=1)
    except (AttributeError, ImportError):
        return df
