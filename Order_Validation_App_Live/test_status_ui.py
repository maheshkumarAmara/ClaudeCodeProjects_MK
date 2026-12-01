"""Checks for status_ui.py: the shared status kinds, colours and summary strip.
Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_status_ui.py"""

import re

import pandas as pd

import status_ui as su

# ── which kind a status text stands for ───────────────────────────────────────
assert su.kind_of("✅ PASS") == su.PASS
assert su.kind_of("❌ FAIL — Quantity mismatch") == su.FAIL
assert su.kind_of("⚠️ WARNING") == su.WARN
assert su.kind_of("ℹ️ N/A") == su.INFO
assert su.kind_of("") == su.INFO and su.kind_of("12.5") == su.INFO
# a failure outranks a pass, a pass outranks a warning: one bad cell makes the whole row red
assert su.kind_of("✅ PASS ❌ FAIL") == su.FAIL
assert su.kind_of("⚠️ WARNING ✅ PASS") == su.PASS
# the labels the validators show round-trip to their own kind
for kind, label in su.LABEL.items():
    assert su.kind_of(label) == kind, (kind, label)

# every kind has a colour in both palettes
assert sorted(su.ROW_COLORS) == sorted(su.GRID_COLORS) == sorted([su.PASS, su.FAIL, su.WARN, su.INFO])
assert su.row_colors(su.FAIL) == su.ROW_COLORS[su.FAIL]


# ── colours: the meaning of each hue, and text that can be read on its background ─────────────────────────────────────
def _rgb(css):
    """(r, g, b, alpha) of '#rrggbb' or 'rgba(r,g,b,a)'."""
    if css.startswith("#"):
        return int(css[1:3], 16), int(css[3:5], 16), int(css[5:7], 16), 1.0
    r, g, b, a = (float(x) for x in re.match(r"rgba\(([^)]*)\)", css).group(1).split(","))
    return r, g, b, a


def _luminance(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(fg, bg, behind):
    """WCAG contrast ratio of text colour fg on bg (which may be translucent) over an opaque colour `behind`."""
    f, b, base = _rgb(fg), _rgb(bg), _rgb(behind)
    blended = tuple(base[i] * (1 - b[3]) + b[i] * b[3] for i in range(3))
    hi, lo = sorted((_luminance(f), _luminance(blended)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)

# green means pass, red means fail: a swap would show a green "Failed" tile
assert su.ACCENT[su.PASS] == "#00b894" and su.ACCENT[su.FAIL] == "#d63031"
assert _rgb(su.ACCENT[su.PASS])[1] > _rgb(su.ACCENT[su.PASS])[0], "pass must be green"
assert _rgb(su.ACCENT[su.FAIL])[0] > _rgb(su.ACCENT[su.FAIL])[1], "fail must be red"
for palette in (su.ROW_COLORS, su.GRID_COLORS):
    assert _rgb(palette[su.PASS][0])[1] > _rgb(palette[su.PASS][0])[0], "a pass row is green"
    assert _rgb(palette[su.FAIL][0])[0] > _rgb(palette[su.FAIL][0])[1], "a fail row is red"
    assert _rgb(palette[su.WARN][0])[0] > _rgb(palette[su.WARN][0])[2], "a warning row is amber (more red than blue)"
    assert _rgb(palette[su.INFO][0])[2] > _rgb(palette[su.INFO][0])[0], "an info row is blue"

# st.dataframe is drawn on white, so its row text must be readable on its tint over white (WCAG AA is 4.5)
for kind, (bg, fg) in su.GRID_COLORS.items():
    assert contrast(fg, bg, "#ffffff") >= 4.5, f"{kind}: text {fg} on {bg} over white is {contrast(fg, bg, '#ffffff'):.1f}:1"
# Order Validation's HTML table is drawn on a dark card (#0d1b2a), where the light text is the readable one
for kind, (bg, fg) in su.ROW_COLORS.items():
    assert contrast(fg, bg, "#0d1b2a") >= 4.5, f"{kind}: text {fg} on {bg} over dark is {contrast(fg, bg, '#0d1b2a'):.1f}:1"


# ── the summary strip ─────────────────────────────────────────────────────────
def tiles(html):
    return re.findall(r'letter-spacing:0\.5px;">([^<]+)</div>\s*<div style="font-size:2rem; font-weight:700; color:[^"]+;">([^<]+)</div>', html)

# Order Validation's form: Total / Passed / Failed / Info, with its original labels
assert tiles(su.summary_strip_html(10, 6, 3, 1)) == [("Total Checks", "10"), ("Passed ✅", "6"), ("Failed ❌", "3"), ("Info ℹ️", "1")]
assert tiles(su.summary_strip_html(10, 6, 3, 1, info_label="Info/NA"))[3] == ("Info/NA ℹ️", "1")
# no info tile unless asked; zero is a number, not a missing tile
assert tiles(su.summary_strip_html(5, 5, 0)) == [("Total Checks", "5"), ("Passed ✅", "5"), ("Failed ❌", "0")]
assert len(tiles(su.summary_strip_html(5, 5, 0, info=0))) == 4
# the EDI Analyzer's form: a warnings tile between Passed and Failed, and its own wording
t = tiles(su.summary_strip_html(26, 25, 1, warned=1, total_label="Segments read", passed_label="Segments OK",
                                failed_label="Errors", warned_label="Warnings"))
assert t == [("Segments read", "26"), ("Segments OK ✅", "25"), ("Warnings ⚠️", "1"), ("Errors ❌", "1")]
assert "warn" not in su.summary_strip_html(1, 1, 0).lower()
# a count of 0 for warnings still draws the tile
assert ("Warnings ⚠️", "0") in tiles(su.summary_strip_html(3, 3, 0, warned=0))
# the markup is one flex row
html = su.summary_strip_html(1, 1, 0)
assert html.startswith('<div style="display:flex; gap:1rem; margin-bottom:1.2rem;">') and html.endswith("</div>")
assert html.count("<div") == html.count("</div>")


# ── row tinting ───────────────────────────────────────────────────────────────
df = pd.DataFrame({"Segment": ["ISA", "N1", "ZZZ", "BEG"], "Result": ["✅ PASS", "ℹ️ N/A", "⚠️ WARNING", "❌ FAIL"]})
styled = su.tint_rows(df, "Result")
if styled is df:                        # no jinja2 new enough for pandas: tint_rows fell back to the plain DataFrame
    print("(row tint skipped: this Python's jinja2 is too old for pandas' Styler; the fallback returned the plain table)")
else:
    html = styled.to_html()
    for kind in (su.PASS, su.INFO, su.WARN, su.FAIL):
        assert su.GRID_COLORS[kind][0] in html, kind
    # The whole row is painted, not just the status cell. The Styler writes one rule per row (cells with the same
    # style are grouped), so each row's rule must name every column of that row.
    for row, kind in enumerate((su.PASS, su.INFO, su.WARN, su.FAIL)):
        rule = re.search(r"(#T_\w+_row%d_col0[^{]*)\{([^}]*)\}" % row, html)
        assert rule, f"no style rule for row {row}"
        assert f"row{row}_col1" in rule.group(1), f"row {row}: the Result column is painted but the Segment column is not"
        assert su.GRID_COLORS[kind][0] in rule.group(2) and su.GRID_COLORS[kind][1] in rule.group(2), (row, kind)

# the page must never crash if the Styler is unavailable
class NoStyle:
    @property
    def style(self):
        raise AttributeError("The '.style' accessor requires jinja2")
plain = NoStyle()
assert su.tint_rows(plain, "Result") is plain
class NoModule:
    @property
    def style(self):
        raise ImportError("Missing optional dependency 'jinja2'")
nm = NoModule()
assert su.tint_rows(nm, "Result") is nm

print("status_ui: all checks passed")
