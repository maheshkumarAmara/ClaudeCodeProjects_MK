"""Checks for edi_analyzer.py. Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_edi_analyzer.py"""

import edi_analyzer as ea

ISA = "ISA*00*          *00*          *ZZ*DISTRIBUTOR    *ZZ*RUBRIK         *261106*1015*U*00401*000000123*0*T*>~"


def build(body_segments, n_tx=1, gs06="123", isa13="000000123"):
    """A full interchange around the given ST..SE bodies, with correct SE/GE/IEA counts."""
    return body_segments


def good_850():
    st_body = [
        "ST*850*0001",
        "BEG*00*SA*DIST-PO-9001**20261106",
        "CUR*BY*USD",
        "REF*QN*Q-923011",
        "REF*CO*ENDUSER-77",
        "ITD*01*3*****45",
        "DTM*002*20270101",
        "N1*BT*ACME DISTRIBUTION*92*A100",
        "N3*1 MAIN ST",
        "N4*PALO ALTO*CA*94304*US",
        "N1*ST*ACME EAST WAREHOUSE",
        "N3*9 DOCK RD",
        "N4*BOSTON*MA*02110*US",
        "PER*SH*PAT SHIPPER*EM*pat@acme.example",
        "PO1*1*10*EA*125.50*PE*VP*RBK-SW-ABC-12M",
        "PID*F****Rubrik subscription 12 Months",
        "DTM*196*20270101",
        "DTM*197*20271231",
        "PO1*2*5*EA*300*PE*VP*RBK-HW-XYZ",
        "CTT*2",
    ]
    se = f"SE*{len(st_body) + 1}*0001"
    segs = [ISA.rstrip("~").rstrip("~"), "GS*PO*DISTRIBUTOR*RUBRIK*20261106*1015*123*X*004010"] + st_body + [se, "GE*1*123", "IEA*1*000000123"]
    return "~".join(segs) + "~"


def run():
    # ---------------------------------------------------------------- a clean file
    a = ea.analyze(good_850())
    assert a.ok_to_read, a.fatal
    assert (a.element_sep, a.sub_sep, a.segment_term) == ("*", ">", "~")
    s = ea.summary(a)
    assert s["transactions"] == 1 and s["lines"] == 2, s
    assert s["errors"] == 0, [i for i in a.all_issues() if i["level"] == "ERROR"]
    assert s["warnings"] == 0, [i["message"] for i in a.all_issues()]   # a clean file must give no warnings, either
    # positions: ISA is 1, GS is 2, ST is 3; ST is position 1 inside the transaction
    assert [x.position for x in a.segments][:4] == [1, 2, 3, 4]
    st = next(x for x in a.segments if x.seg_id == "ST")
    assert st.position == 3 and st.tx_position == 1
    beg = next(x for x in a.segments if x.seg_id == "BEG")
    assert beg.tx_position == 2 and beg.requirement == "M" and "DIST-PO-9001" in beg.detail
    tx = a.transactions[0]
    assert tx.po_number == "DIST-PO-9001" and tx.po_date == "2026-11-06"
    assert tx.declared_count == tx.actual_count, (tx.declared_count, tx.actual_count)
    assert tx.declared_lines == tx.actual_lines == 2
    # required vs optional
    by_id = {x.seg_id: x for x in a.segments}
    assert by_id["ST"].requirement == "M" and by_id["CUR"].requirement == "O" and by_id["PO1"].requirement == "M"
    # loops
    ship_n3 = [x for x in a.segments if x.seg_id == "N3"][1]
    assert ship_n3.loop == "N1 loop: Ship-to", ship_n3.loop
    per = next(x for x in a.segments if x.seg_id == "PER")
    assert per.loop == "N1 loop: Ship-to", per.loop        # the shipping contact sits in the ST loop
    po1s = [x for x in a.segments if x.seg_id == "PO1"]
    assert po1s[0].loop == "Line 1" and po1s[1].loop == "Line 2"
    assert [x for x in a.segments if x.seg_id == "PID"][0].loop == "Line 1"
    # element table: BEG04 is optional and empty, BEG03 is required and present
    rows = {r["Element"]: r for r in ea.element_table(beg)}
    assert rows["BEG03"]["Required"] == "Required" and rows["BEG03"]["Status"] == "OK"
    assert rows["BEG04"]["Required"] == "Optional" and rows["BEG04"]["Status"] == "Empty (optional)"
    assert "distributor PO number" in rows["BEG03"]["Note"]
    print("clean 850 ok")

    # ---------------------------------------------------------------- other delimiters (~ and {), one line
    alt = good_850().replace("*", "~").replace("~", "{", 0)  # elements: *→~ , then terminator below
    raw = good_850()
    alt = raw.replace("~", "\x00").replace("*", "~").replace("\x00", "{")
    # ISA16 and the terminator must still be in positions 104 and 105: ISA16 '>' then '{'
    b = ea.analyze(alt)
    assert b.ok_to_read, b.fatal
    assert (b.element_sep, b.segment_term) == ("~", "{"), (b.element_sep, b.segment_term)
    assert ea.summary(b)["errors"] == 0 and ea.summary(b)["lines"] == 2
    print("alternate delimiters ok")

    # ---------------------------------------------------------------- line breaks between segments, BOM, leading blank
    c = ea.analyze(("﻿\n  " + good_850().replace("~", "~\r\n")).encode("utf-8"))
    assert c.ok_to_read and ea.summary(c)["errors"] == 0 and len(c.segments) == len(a.segments)
    print("line breaks / BOM ok")

    # ---------------------------------------------------------------- two orders in one file
    one = good_850()
    st_start = one.index("ST*850")
    se_end = one.index("GE*")
    second = one[st_start:se_end].replace("0001", "0002").replace("DIST-PO-9001", "DIST-PO-9002")
    two = one[:se_end] + second + "GE*2*123~IEA*1*000000123~"
    d = ea.analyze(two)
    assert len(d.transactions) == 2, len(d.transactions)
    assert [t.po_number for t in d.transactions] == ["DIST-PO-9001", "DIST-PO-9002"]
    assert [t.control_number for t in d.transactions] == ["0001", "0002"]
    # position inside each transaction restarts at 1
    sts = [x for x in d.segments if x.seg_id == "ST"]
    assert [x.tx_position for x in sts] == [1, 1]
    assert ea.summary(d)["errors"] == 0, [i for i in d.all_issues() if i["level"] == "ERROR"]
    print("two transactions ok")

    # ---------------------------------------------------------------- defects are caught, and say where
    def errors(text):
        return [i["message"] for i in ea.analyze(text).all_issues() if i["level"] == "ERROR"]

    import re
    g = good_850()
    true_count = int(re.search(r"SE\*(\d+)\*0001", g).group(1))
    wrong_se = g.replace(f"SE*{true_count}*0001", f"SE*{true_count - 1}*0001")
    assert wrong_se != g, "the test must actually change the file"
    assert any(f"SE01 says {true_count - 1}" in m for m in errors(wrong_se)), errors(wrong_se)

    wrong_ctt = good_850().replace("CTT*2", "CTT*5")
    assert any("CTT01 says 5" in m for m in errors(wrong_ctt)), errors(wrong_ctt)

    no_beg03 = good_850().replace("BEG*00*SA*DIST-PO-9001**20261106", "BEG*00*SA***20261106")
    assert any("BEG03" in m and "mandatory" in m for m in errors(no_beg03)), errors(no_beg03)

    bad_date = good_850().replace("DTM*002*20270101", "DTM*002*20271399")
    assert any("not a valid CCYYMMDD" in m for m in errors(bad_date)), errors(bad_date)

    bad_qty = good_850().replace("PO1*1*10*EA", "PO1*1*ten*EA")
    assert any("PO102" in m and "not a number" in m for m in errors(bad_qty)), errors(bad_qty)

    no_product = good_850().replace("*PE*VP*RBK-SW-ABC-12M", "*PE")
    assert any("No product ID" in m for m in errors(no_product)), errors(no_product)

    not_850 = good_850().replace("ST*850", "ST*810")
    assert any("not 850" in m for m in errors(not_850)), errors(not_850)

    no_ge = good_850().replace("GE*1*123~", "")
    assert any("Missing GE" in m for m in errors(no_ge)), errors(no_ge)

    wrong_iea = good_850().replace("IEA*1*000000123", "IEA*1*000000999")
    assert any("IEA02" in m for m in errors(wrong_iea)), errors(wrong_iea)

    # missing mandatory element at the end of a segment (segment cut short)
    short_beg = good_850().replace("BEG*00*SA*DIST-PO-9001**20261106", "BEG*00*SA*DIST-PO-9001")
    assert any("BEG05" in m for m in errors(short_beg)), errors(short_beg)

    # no PO1 at all
    no_lines = ea.analyze(good_850().replace("PO1*1*10*EA*125.50*PE*VP*RBK-SW-ABC-12M~", "").replace("PO1*2*5*EA*300*PE*VP*RBK-HW-XYZ~", ""))
    assert any("no PO1" in i["message"] for i in no_lines.all_issues()), [i["message"] for i in no_lines.all_issues()]

    # a segment outside ST..SE
    outside = good_850().replace("GS*PO", "REF*XX*1~GS*PO", 1)
    assert any("outside an ST..SE" in m for m in errors(outside)), errors(outside)
    print("defects caught ok")

    # ---------------------------------------------------------------- warnings (not errors)
    w = ea.analyze(good_850().replace("N1*ST*ACME EAST WAREHOUSE~N3*9 DOCK RD~N4*BOSTON*MA*02110*US~PER*SH*PAT SHIPPER*EM*pat@acme.example~", ""))
    msgs = [i["message"] for i in w.all_issues() if i["level"] == "WARNING"]
    assert any("No N1 party with qualifier ST" in m for m in msgs), msgs
    odd = ea.analyze(good_850().replace("RBK-HW-XYZ", "RBK-HW-XYZ*ZZ*ODD").replace("*PE*VP*RBK-HW", "*PE*QQ*RBK-HW"))
    assert any("qualifier 'QQ'" in i["message"] for i in odd.all_issues()), [i["message"] for i in odd.all_issues()]
    print("warnings ok")

    # ---------------------------------------------------------------- files that are not an 850 do not crash
    for bad in (b"", b"hello world", b"%PDF-1.7 ...", b'{"qty": 1}', b"\xff\xfe\x00\x01", ISA.encode()[:50], "ISA".encode()):
        r = ea.analyze(bad)
        assert not r.ok_to_read and r.fatal, bad
    r = ea.analyze(ISA.replace("*", "A", 1))        # separator is a letter
    assert not r.ok_to_read
    r = ea.analyze(ISA)                              # header only
    assert r.ok_to_read and any("Missing GS" in i["message"] or "Missing" in i["message"] for i in r.all_issues())
    print("non-850 input ok")

    # ---------------------------------------------------------------- helpers
    assert ea.segment_table(a)[0]["Segment"] == "ISA" and len(ea.segment_table(a)) == len(a.segments)
    ref = ea.rules_reference()
    assert any(r["Segment"] == "BEG" and r["Required"] == "Required" for r in ref)
    assert any(r["Segment"] == "CUR" and r["Required"] == "Optional" for r in ref)
    print("helpers ok")
    print("ALL PASSED")


def run_definitions():
    """Behaviour that came with the complete X12 004010 element table (edi_850_definitions.py)."""
    g = good_850()

    def issues(old, new, level=None):
        assert old in g, old
        return [i["message"] for i in ea.analyze(g.replace(old, new)).all_issues() if level is None or i["level"] == level]

    # an element the old table did not know about is valid now: a second product pair on a line
    second_pair = g.replace("PO1*1*10*EA*125.50*PE*VP*RBK-SW-ABC-12M", "PO1*1*10*EA*125.50*PE*VP*RBK-SW-ABC-12M*UP*012345678905")
    seg = next(s for s in ea.analyze(second_pair).segments if s.seg_id == "PO1")
    assert {e.ref: e.status for e in seg.elements}["PO108"] == "OK" and not [i for i in seg.issues if "not defined" in i["message"]]
    assert ea.analyze(second_pair).all_issues() == []

    # PER04 allows 80 characters, not 256
    assert [m for m in issues("pat@acme.example", "x" * 80) if "PER04" in m] == []
    assert any("PER04" in m and "maximum is 80" in m for m in issues("pat@acme.example", "x" * 81))

    # syntax rules (warnings, because a partner's guide can differ)
    only_per03 = issues("PER*SH*PAT SHIPPER*EM*pat@acme.example", "PER*SH*PAT SHIPPER*EM")
    assert any("P0304" in m for m in only_per03) and not issues("PER*SH*PAT SHIPPER*EM*pat@acme.example", "PER*SH*PAT SHIPPER*EM", "ERROR")
    assert any("L03040513" in m for m in issues("ITD*01*3*****45", "ITD*01*3*5****45"))
    assert not [m for m in issues("ITD*01*3*****45", "ITD*01*3*****45") if "ITD" in m]      # ITD07 alone is valid

    # each of these defects is reported exactly once (the generic rule replaced older hand-written checks)
    for old, new, needle in [("REF*CO*ENDUSER-77", "REF*CO", "R0203"),
                             ("N1*ST*ACME EAST WAREHOUSE", "N1*ST", "R0203"),
                             ("DTM*002*20270101", "DTM*002", "R020305")]:
        got = issues(old, new, "ERROR")
        assert len(got) == 1 and needle in got[0], (needle, got)
    # an impossible calendar day is its own error, once; a wrong shape is a length error, not also a calendar error
    assert issues("DTM*002*20270101", "DTM*002*20271399", "ERROR") == ["DTM02 '20271399' is not a valid CCYYMMDD date"]
    assert len(issues("DTM*002*20270101", "DTM*002*2027-01-01", "ERROR")) == 1
    # quantity and price that are not numbers stay ERRORs, and once
    assert issues("PO1*1*10*EA", "PO1*1*ten*EA", "ERROR") == ["PO102 quantity 'ten' is not a number"]
    assert issues("125.50", "12,50", "ERROR") == ["PO104 unit price '12,50' is not a number"]

    # generic type checks (warnings)
    assert any("SE01" in m and "N0" in m for m in issues("SE*21*0001", "SE*2x*0001"))
    assert any("CTT01" in m and "N0" in m for m in issues("CTT*2", "CTT*two"))

    # element_table carries the data type
    beg = next(s for s in ea.analyze(g).segments if s.seg_id == "BEG")
    rows = {r["Element"]: r for r in ea.element_table(beg)}
    assert rows["BEG03"]["Type"] == "AN" and rows["BEG05"]["Type"] == "DT"
    per = next(s for s in ea.analyze(g).segments if s.seg_id == "PER")
    assert {r["Element"]: r["Required"] for r in ea.element_table(per)}["PER04"] == "Conditional"
    print("definitions behaviour ok")


if __name__ == "__main__":
    run()
    run_definitions()
