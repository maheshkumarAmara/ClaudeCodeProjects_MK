"""Checks for the EDI 850 template: the definitions, template_rows and the Excel export.
Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_edi_template.py"""

import io
import re

import openpyxl

import edi_850_definitions as defs
import edi_analyzer as ea
import edi_template_xlsx as x
import test_edi_analyzer as t

# Element counts read from the published X12 004010 segment pages
COUNTS = {"ISA": 16, "GS": 8, "ST": 2, "BEG": 12, "CUR": 21, "REF": 4, "PER": 9, "ITD": 15, "FOB": 9, "DTM": 6,
          "TD5": 15, "N1": 6, "N2": 2, "N3": 2, "N4": 6, "PO1": 25, "PID": 9, "SLN": 28, "AMT": 3, "NTE": 2,
          "MSG": 3, "CTT": 7, "SE": 2, "GE": 2, "IEA": 2}
TYPES = {"ID", "AN", "DT", "TM", "N0", "N2", "R", "Comp"}


def test_definitions():
    assert set(defs.DEFINITIONS) == set(COUNTS) and len(COUNTS) == 25
    assert sorted(defs.TEMPLATE_ORDER) == sorted(COUNTS) and len(set(defs.TEMPLATE_ORDER)) == 25
    for sid, n in COUNTS.items():
        d = defs.DEFINITIONS[sid]
        els = d["elements"]
        assert len(els) == n, (sid, len(els), n)
        assert [e["id"] for e in els] == [f"{sid}{i:02d}" for i in range(1, n + 1)], sid
        assert d["name"] and d["purpose"] and d["example"].startswith(sid + "*"), sid
        for e in els:
            assert e["usage"] in ("M", "O", "C"), e
            assert e["type"] in TYPES, e
            assert e["name"].strip() and e["desc"].strip(), e
            if e["type"] == "Comp":
                assert e["min"] is None and e["max"] is None, e
            else:
                assert isinstance(e["min"], int) and isinstance(e["max"], int) and 1 <= e["min"] <= e["max"], e
        for rule in d["rules"]:
            assert rule[0] in "RPCLE" and len(rule) % 2 == 1, (sid, rule)
            assert all(1 <= int(rule[i:i + 2]) <= n for i in range(1, len(rule), 2)), (sid, rule, n)
        for eid in defs.RUBRIK_NEEDS.get(sid, {}):
            assert eid in {e["id"] for e in els}, (sid, eid)
    assert sum(len(d["elements"]) for d in defs.DEFINITIONS.values()) == 216
    # values read from the published pages
    pick = lambda eid: next(e for d in defs.DEFINITIONS.values() for e in d["elements"] if e["id"] == eid)
    for eid, want in {"PO102": ("C", "R", 1, 15), "PO107": ("C", "AN", 1, 48), "PER04": ("C", "AN", 1, 80),
                      "ITD07": ("O", "N0", 1, 3), "BEG03": ("M", "AN", 1, 22), "N102": ("C", "AN", 1, 60),
                      "DTM03": ("C", "TM", 4, 8), "GS06": ("M", "N0", 1, 9), "ISA13": ("M", "N0", 9, 9),
                      "CTT01": ("M", "N0", 1, 6), "SE01": ("M", "N0", 1, 10), "MSG01": ("M", "AN", 1, 264)}.items():
        e = pick(eid)
        assert (e["usage"], e["type"], e["min"], e["max"]) == want, (eid, e)
    # analyzer tables are derived from the definitions
    assert ea.ELEMENTS["PO1"][-1][0] == "PO125" and ea.ELEMENTS["BEG"][-1][0] == "BEG12"
    assert ea.ELEMENT_TYPES["ISA13"] == "N0"
    print("definitions ok")


def test_template_rows_blank():
    rows = ea.template_rows()
    assert rows[0] == {"kind": "header", "cells": ["Element ID", "Element Name", "Usage", "Type", "Length", "Description"]}
    kinds = [r["kind"] for r in rows]
    assert kinds.count("segment") == 25 and kinds.count("element") == 216
    i = 1
    for sid in defs.TEMPLATE_ORDER:
        assert rows[i]["kind"] == "segment" and rows[i]["segment"] == sid
        n = COUNTS[sid]
        assert all(r["kind"] == "element" and r["segment"] == sid for r in rows[i + 1:i + 1 + n]), sid
        i += 1 + n
    assert i == len(rows)
    isa01 = next(r for r in rows if r.get("id") == "ISA01")
    assert (isa01["usage"], isa01["type"], isa01["length"]) == ("M", "ID", "2/2")
    assert isa01["description"] == "00 = No Authorization Information"
    assert next(r for r in rows if r.get("id") == "REF04")["length"] == ""          # composite: no length
    assert "value" not in isa01 and "status" not in isa01                           # blank: no file columns
    # Rubrik note shows in the description
    assert "Rubrik reads this as: distributor PO number" in next(r for r in rows if r.get("id") == "BEG03")["description"]
    # a segment filter keeps the template order
    only = ea.template_rows(segments=["PO1", "BEG"])
    assert [r["segment"] for r in only if r["kind"] == "segment"] == ["BEG", "PO1"]
    print("blank template ok")


def test_template_rows_filled():
    a = ea.analyze(t.good_850())
    rows = ea.template_rows(a)
    assert rows[0]["cells"][-2:] == ["Value in file", "Status"]
    get = lambda eid: next(r for r in rows if r.get("id") == eid)
    assert (get("BEG03")["value"], get("BEG03")["status"]) == ("DIST-PO-9001", "Found")
    assert get("BEG04")["status"] == "Not used"                         # optional and empty
    assert get("PO107")["value"] == "RBK-SW-ABC-12M" and get("PER04")["value"] == "pat@acme.example"
    assert get("FOB01")["status"] == "Segment not in file"               # this file has no FOB or TD5
    assert get("ITD12")["status"] == "Not used"                          # a fallback field is not flagged while ITD07 is there
    seg = next(r for r in rows if r["kind"] == "segment" and r["segment"] == "BEG")
    assert seg["example"].startswith("BEG*00*SA*DIST-PO-9001") and seg["position"].startswith("File position 4")
    assert next(r for r in rows if r["kind"] == "segment" and r["segment"] == "FOB")["position"] == "Not in this file"
    # a mandatory element that is empty is Missing; a Rubrik-read primary field too
    bad = ea.analyze(t.good_850().replace("BEG*00*SA*DIST-PO-9001**20261106", "BEG*00*SA***20261106")
                     .replace("PO1*1*10*EA*125.50*PE", "PO1*1**EA*125.50*PE"))
    fb = ea.template_rows(bad)
    assert next(r for r in fb if r.get("id") == "BEG03")["status"] == "Missing"
    assert next(r for r in fb if r.get("id") == "PO102")["status"] == "Missing (Rubrik reads it)"
    # an unreadable file falls back to the blank template
    nope = ea.template_rows(ea.analyze("not edi"))
    assert nope[0]["cells"] == ea.TEMPLATE_COLUMNS and "value" not in next(r for r in nope if r["kind"] == "element")
    # table form
    tbl = ea.template_table(a, segments=["BEG"])
    assert tbl[0]["Element ID"] == "BEG - Beginning Segment for Purchase Order" and len(tbl) == 1 + 12
    assert set(tbl[1]) == {"Element ID", "Element Name", "Usage", "Type", "Length", "Description", "Value in file", "Status"}
    print("filled template ok")


def _inspect(data):
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    return ws


def test_excel_blank():
    ws = _inspect(x.build_bytes())
    assert ws.max_row == 1 + 25 + 216 and ws.max_column == 6
    assert [c.value for c in ws[1]] == ["Element ID", "Element Name", "Usage", "Type", "Length", "Description"]
    assert ws["A1"].fill.fgColor.rgb.endswith("FFFF00") and ws["A1"].font.bold and ws.freeze_panes == "A2"
    merged = sorted(ws.merged_cells.ranges, key=lambda m: m.min_row)
    assert len(merged) == 25
    r = 2
    for sid in defs.TEMPLATE_ORDER:                       # each banner is merged on its own row, right above its elements
        assert merged[defs.TEMPLATE_ORDER.index(sid)].min_row == r and merged[defs.TEMPLATE_ORDER.index(sid)].max_col == 6, sid
        assert ws.cell(r, 1).value.startswith(f"{sid} - ")
        assert ws.cell(r, 1).fill.fgColor.rgb.endswith("75FBFD")
        assert ws.cell(r + 1, 1).value == f"{sid}01"
        r += 1 + COUNTS[sid]
    assert r == ws.max_row + 1
    # the first rows match the team's template
    assert [ws.cell(3, c).value for c in range(1, 7)] == ["ISA01", "Authorization Information Qualifier", "M", "ID", "2/2", "00 = No Authorization Information"]
    banner = ws["A2"].value
    assert banner.startswith("ISA - Interchange Control Header\nPurpose: The \"outer envelope\"") and "\nExample: ISA*00*" in banner
    assert not [c.coordinate for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert all(ws.row_dimensions[i].height for i in range(1, ws.max_row + 1))
    print("excel blank ok")


def test_excel_filled():
    ws = _inspect(x.build_bytes(ea.analyze(t.good_850())))
    assert ws.max_column == 8 and ws["G1"].value == "Value in file" and ws["H1"].value == "Status"
    assert len(ws.merged_cells.ranges) == 25 and all(m.max_col == 8 for m in ws.merged_cells.ranges)
    beg03 = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "BEG03")
    assert ws.cell(beg03, 7).value == "DIST-PO-9001" and ws.cell(beg03, 8).value == "Found"
    assert ws.cell(beg03, 8).fill.fgColor.rgb.endswith("C6EFCE")
    assert "In this file: BEG*00*SA*DIST-PO-9001" in next(ws.cell(r, 1).value for r in range(1, ws.max_row + 1)
                                                         if str(ws.cell(r, 1).value).startswith("BEG - "))
    bad = ea.analyze(t.good_850().replace("BEG*00*SA*DIST-PO-9001**20261106", "BEG*00*SA***20261106"))
    ws2 = _inspect(x.build_bytes(bad))
    r2 = next(r for r in range(1, ws2.max_row + 1) if ws2.cell(r, 1).value == "BEG03")
    assert ws2.cell(r2, 8).value == "Missing" and ws2.cell(r2, 8).fill.fgColor.rgb.endswith("FFC7CE")
    # segment filter
    only = _inspect(x.build_bytes(None, segments=["BEG"]))
    assert only.max_row == 1 + 1 + 12 and len(only.merged_cells.ranges) == 1
    # an unreadable analysis gives the blank layout
    assert _inspect(x.build_bytes(ea.analyze("not edi"))).max_column == 6
    print("excel filled ok")


def test_syntax_rule_text():
    assert ea._rule_text("PER", "P0304") == "if either PER03 or PER04 is present, both are required"
    assert ea._rule_text("REF", "R0203") == "at least one of REF02, REF03 is required"
    assert ea._rule_text("FOB", "C0302") == "if FOB03 is present, FOB02 is required"
    assert ea._rule_text("ITD", "L03040513") == "if ITD03 is present, at least one of ITD04, ITD05, ITD13 is required"
    print("rule text ok")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ALL PASSED")
