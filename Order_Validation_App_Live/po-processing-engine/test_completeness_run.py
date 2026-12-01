"""Tests for the run details, pages and review output of the completeness validator.

Run from this folder:  python -m pytest test_completeness_run.py -q
"""

import copy

import pytest

from pdf_engine import completeness as cp
from test_completeness import _failed, _finding, _result


def _pages(result: dict, *pages: dict) -> dict:
    result = copy.deepcopy(result)
    result["meta"]["pages"] = list(pages)
    result["meta"]["page_count"] = len(pages)
    return result


def _page(page=1, anchor=6, model=6, **extra) -> dict:
    return {"page": page, "anchor_sku_count": anchor, "model_sku_count": model, "retried": False, "retry_stage": None,
            "retry_reasons": [], "model_sku_count_after_retry": None, "retry_kept": None, **extra}


def test_run_details_carry_the_whole_meta_block():
    result = _result()
    result["correlation_id"], result["trace_id"] = "corr-1", "trace-1"
    result["meta"].update(page_count=1, llm_model="claude-sonnet-5", llm_calls=2, input_tokens=12240,
                          output_tokens=1109, latency_s=4.9, distributor_version="72a4d1fe8eef",
                          prompt_version="266f7f765236", checksum_line_sum=10.0, checksum_expected=10.0,
                          checksum_basis="total", sku_fixes=[{"index": 2, "original": "A", "corrected": "B"}],
                          retried_pages=[])
    run = cp.validate(result)["run"]
    assert (run["correlation_id"], run["trace_id"], run["status"]) == ("corr-1", "trace-1", "success")
    assert run["llm"] == {"model": "claude-sonnet-5", "calls": 2, "failures": 0, "input_tokens": 12240,
                          "output_tokens": 1109, "latency_s": 4.9}
    assert run["checksum"] == {"ok": True, "line_sum": 10.0, "expected": 10.0, "basis": "total"}
    assert run["page_count"] == 1 and run["lines_in_order"] == 3
    assert run["sku_fixes"] == [{"index": 2, "original": "A", "corrected": "B"}]


def test_a_page_whose_counts_agree_is_ok():
    report = cp.validate(_pages(_result(), _page(1, 6, 6)))
    assert [p["status"] for p in report["pages"]] == ["ok"]
    assert not [f for f in report["findings"] if f["check"].startswith("page_count")]


def test_a_retry_that_fixed_the_count_is_information():
    page = _page(5, anchor=2, model=1, retried=True, retry_stage="row_count", retry_reasons=["row_count_short"],
                 model_sku_count_after_retry=2, retry_kept=True)
    result = _pages(_result(), page)
    result["meta"]["retried_pages"] = [5]
    report = cp.validate(result)
    assert report["pages"][0]["status"] == "retried" and report["pages"][0]["final"] == 2
    assert _finding(report, "page_retried:5")["severity"] == cp.INFO
    assert report["ok"]


def test_a_retry_that_was_not_kept_leaves_a_warning():
    page = _page(1, anchor=16, model=8, retried=True, retry_stage="row_count", retry_reasons=["row_count_short"],
                 model_sku_count_after_retry=8, retry_kept=False)
    result = _pages(_result(), page)
    result["meta"]["retried_pages"] = [1]
    report = cp.validate(result)
    assert report["pages"][0]["status"] == "count_differs"
    finding = _finding(report, "page_count:1")
    assert finding["severity"] == cp.WARNING and "16" in finding["detail"] and "8" in finding["detail"]
    assert report["ok"]  # the agent's own flag, not a defect in the block


def test_retried_pages_must_match_the_per_page_flags():
    result = _pages(_result(), _page(1, retried=True, retry_stage="row_count", model_sku_count_after_retry=6, retry_kept=True))
    result["meta"]["retried_pages"] = []
    assert _finding(cp.validate(result), "meta.retried_pages")["severity"] == cp.WARNING


def test_fewer_pages_listed_than_page_count_is_information_only():
    result = _pages(_result(), _page(1))
    result["meta"]["page_count"] = 4
    report = cp.validate(result)
    assert _finding(report, "meta.pages")["severity"] == cp.INFO and report["ok"]


def test_sku_fixes_are_listed():
    result = _result()
    result["meta"]["sku_fixes"] = [{"index": 13, "original": "RS-FT-BE-NCDPE-PP", "corrected": "RS-FT-BE-NCD-PE-PP"}]
    finding = _finding(cp.validate(result), "sku_fix")
    assert finding["severity"] == cp.INFO and "RS-FT-BE-NCD-PE-PP" in finding["detail"]


def test_review_items_are_returned_as_the_agent_gave_them():
    result = _result()
    result["review"] = [{"type": "sku", "index": 6, "page": 1, "value": "RS-PF-CAR4-PE", "candidates": ["RS-PF-CAR3-PE"]},
                        {"type": "po_number_format", "value": "X", "distributor": "nox/japan"}]
    report = cp.validate(result)
    assert report["run"]["review"] == result["review"]
    assert _finding(report, "review")["severity"] == cp.WARNING


@pytest.mark.parametrize("meta", [{}, {"pages": "nope"}, {"pages": [1, None, "x"]}, {"pages": [{}]}])
def test_odd_meta_never_raises(meta):
    result = _result()
    result["meta"] = {**result["meta"], **meta}
    report = cp.validate(result)
    assert isinstance(report["pages"], list) and isinstance(report["run"], dict)


def test_malformed_input_has_empty_run_and_pages():
    report = cp.validate([1])
    assert report["run"] is None and report["pages"] == []
