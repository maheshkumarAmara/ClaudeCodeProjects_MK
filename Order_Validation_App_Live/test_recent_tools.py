"""Checks for the recent-tools list in theme.py (_record_visit): visits recorded from several processes at once must
not be lost, and the file must never be left half-written.
Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_recent_tools.py
(or ./run_tests.sh, which picks the app's interpreter). Run it as a script, not under pytest: theme.py imports
streamlit, and in a Python whose streamlit and starlette disagree that import fails once and every later test then
reports "DeltaGeneratorSingleton instance already exists", which hides the real cause."""

import json
import multiprocessing as mp
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    import streamlit  # noqa: F401  (theme.py needs it)
except Exception as exc:  # a broken install, not a failure of what this file tests
    if __name__ == "__main__":
        sys.exit(f"streamlit cannot be imported with {sys.executable}: {exc}\nRun this with the app's Python (see run_tests.sh).")
    import pytest
    pytest.skip(f"streamlit cannot be imported in this Python: {exc}", allow_module_level=True)

SCRATCH = tempfile.mkdtemp()
os.environ["OV_LOCK_DIR"] = SCRATCH


def _use_scratch_file(theme, name="recent_tools.json"):
    theme.RECENT_FILE = Path(SCRATCH) / "data" / name
    return theme.RECENT_FILE


def _record(args):
    """One 'tab' in its own process: record visits to a few pages."""
    lock_dir, file, keys, start_at = args
    os.environ["OV_LOCK_DIR"] = lock_dir
    import importlib
    import server_guard
    importlib.reload(server_guard)
    import theme
    importlib.reload(theme)
    theme.RECENT_FILE = Path(file)
    while time.time() < start_at:                       # everyone starts at the same instant
        time.sleep(0.001)
    base = datetime(2026, 11, 18, 12, 0, 0)
    for i, key in enumerate(keys):
        # distinct timestamps, far enough apart that the "recorded a minute ago" skip never applies
        theme._record_visit(key, now=base + timedelta(minutes=10 * i + (os.getpid() % 7)))
    return True


def test_concurrent_visits_all_recorded():
    import theme
    file = _use_scratch_file(theme, "concurrent.json")
    file.parent.mkdir(exist_ok=True)
    if file.exists():
        file.unlink()
    keys = list(theme.RECENT_TOOLS)
    assert len(keys) >= 8
    # 8 'tabs', each recording a different page, all at once
    jobs = [(SCRATCH, str(file), [k], time.time() + 3) for k in keys[:8]]
    with mp.get_context("spawn").Pool(8) as pool:
        assert all(pool.map(_record, jobs))
    data = json.loads(file.read_text())                  # valid JSON, not half-written
    got = [e["key"] for e in data]
    assert sorted(got) == sorted(keys[:8]), f"lost a visit: wanted {sorted(keys[:8])}, got {sorted(got)}"
    assert len(got) == len(set(got)), "duplicate entries"
    assert not list(file.parent.glob("*.tmp")), "temporary files left behind"
    print("8 concurrent tabs recorded 8 visits, file valid, no temp files left")


def test_repeated_rounds_never_corrupt():
    import theme
    file = _use_scratch_file(theme, "rounds.json")
    file.parent.mkdir(exist_ok=True)
    if file.exists():
        file.unlink()
    keys = list(theme.RECENT_TOOLS)[:6]
    for round_no in range(5):
        jobs = [(SCRATCH, str(file), [k, keys[(i + 1) % 6]], time.time() + 2) for i, k in enumerate(keys)]
        with mp.get_context("spawn").Pool(6) as pool:
            pool.map(_record, jobs)
        data = json.loads(file.read_text())              # must parse after every round
        assert isinstance(data, list) and all({"key", "opened"} <= set(e) for e in data), data
        assert len({e["key"] for e in data}) == len(data)
    print("5 rounds of 6 concurrent writers: file valid every time")


def test_single_writer_behaviour_unchanged():
    import theme
    file = _use_scratch_file(theme, "single.json")
    file.parent.mkdir(exist_ok=True)
    if file.exists():
        file.unlink()
    t0 = datetime(2026, 11, 18, 9, 0, 0)
    theme._record_visit("pov", now=t0)
    theme._record_visit("soql", now=t0 + timedelta(minutes=5))
    assert [e["key"] for e in json.loads(file.read_text())] == ["soql", "pov"]          # newest first
    theme._record_visit("pov", now=t0 + timedelta(minutes=10))
    assert [e["key"] for e in json.loads(file.read_text())] == ["pov", "soql"]          # moved to the top
    before = file.read_text()
    theme._record_visit("pov", now=t0 + timedelta(minutes=10, seconds=20))             # inside the 60s gap: skipped
    assert file.read_text() == before
    theme._record_visit("not_a_page", now=t0)                                          # unknown keys are ignored
    assert file.read_text() == before
    for i in range(theme.RECENT_MAX + 4):                                              # the list is capped
        theme._record_visit(list(theme.RECENT_TOOLS)[i % len(theme.RECENT_TOOLS)], now=t0 + timedelta(hours=1 + i))
    assert len(json.loads(file.read_text())) <= theme.RECENT_MAX
    print("single-writer behaviour unchanged")


def test_survives_a_stuck_lock():
    """A lock that is held (and never released) must not hang or crash a page: the visit is just skipped."""
    import theme, server_guard
    file = _use_scratch_file(theme, "stuck.json")
    file.parent.mkdir(exist_ok=True)
    held = server_guard.LOCK_DIR / "ov_recent_tools.lock"
    held.write_text("12345")                              # fresh, so not stale
    t0 = time.monotonic()
    try:
        theme._record_visit("pov", now=datetime(2026, 11, 18, 9, 0, 0))
    finally:
        held.unlink()
    assert time.monotonic() - t0 < 9, "waited far too long"
    assert not file.exists() or json.loads(file.read_text()) is not None
    print("a stuck lock is skipped, not fatal")


if __name__ == "__main__":
    import theme
    test_single_writer_behaviour_unchanged()
    test_survives_a_stuck_lock()
    test_concurrent_visits_all_recorded()
    test_repeated_rounds_never_corrupt()
    print("ALL PASSED")
