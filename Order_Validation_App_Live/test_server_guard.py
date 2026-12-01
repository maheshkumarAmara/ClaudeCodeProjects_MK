"""Checks for server_guard.py. Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_server_guard.py"""

import multiprocessing as mp
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

os.environ["OV_LOCK_DIR"] = tempfile.mkdtemp()
import server_guard as sg  # noqa: E402  (after the env var, so it uses the scratch directory)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_mutual_exclusion():
    """Many threads race for one lock: never two inside at once."""
    inside, worst, lock = [0], [0], threading.Lock()

    def work():
        with sg.file_lock("mx"):
            with lock:
                inside[0] += 1
                worst[0] = max(worst[0], inside[0])
            time.sleep(0.01)
            with lock:
                inside[0] -= 1

    ts = [threading.Thread(target=work) for _ in range(20)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert worst[0] == 1, worst
    assert not (sg.LOCK_DIR / "ov_mx.lock").exists()           # released
    print("mutual exclusion ok")


def test_released_on_error():
    try:
        with sg.file_lock("err"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert not (sg.LOCK_DIR / "ov_err.lock").exists()
    with sg.file_lock("err", timeout=1):                        # and it can be taken again
        pass
    print("released on error ok")


def test_timeout_and_stale():
    with sg.file_lock("busy"):
        t0 = time.monotonic()
        try:
            with sg.file_lock("busy", timeout=0.3):
                raise AssertionError("must not get the lock while it is held")
        except sg.LockTimeout:
            pass
        assert 0.25 < time.monotonic() - t0 < 2
    # an abandoned lock file (holder died) is taken over once it is older than stale_after
    p = sg.LOCK_DIR / "ov_dead.lock"
    p.write_text("99999")
    old = time.time() - 120
    os.utime(p, (old, old))
    t0 = time.monotonic()
    with sg.file_lock("dead", timeout=5, stale_after=30):
        pass
    assert time.monotonic() - t0 < 2
    # a fresh lock file is NOT taken over
    p.write_text("99999")
    try:
        with sg.file_lock("dead", timeout=0.3, stale_after=30):
            raise AssertionError("a fresh lock must not be stolen")
    except sg.LockTimeout:
        pass
    p.unlink()
    print("timeout and stale ok")


def _tab(args):
    """One 'browser tab' in its own process: the page's own check-and-start. start() only RECORDS that it ran; the
    parent test process owns the fake server, so the port stays open however long any one tab's process lives."""
    lockdir, port, counter = args
    os.environ["OV_LOCK_DIR"] = lockdir
    import importlib, server_guard
    importlib.reload(server_guard)

    def listening():
        with socket.socket() as s:
            s.settimeout(0.2)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def start():
        with open(counter, "a") as f:                           # one line per start, with the process id
            f.write(f"{os.getpid()}\n")

    return server_guard.start_once("race", listening, start, wait_seconds=8)


def test_start_once_across_processes():
    """Six 'tabs' (processes) arrive together and the port is free: exactly one starts the server.

    The server comes up 0.6s after the first start is recorded, which is what makes the race real, and it is held
    by this (parent) process until the test ends, like a real long-lived server process.
    """
    port = _free_port()
    counter = Path(tempfile.mkdtemp()) / "starts"
    counter.write_text("")
    stop = threading.Event()
    held = []

    def fake_server():
        while not stop.is_set() and not counter.read_text().strip():
            time.sleep(0.02)                                    # wait for the first start
        if stop.is_set():
            return
        time.sleep(0.6)                                         # the server takes a moment to come up
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", port)); srv.listen(32); srv.settimeout(0.2)
        held.append(srv)
        while not stop.is_set():                                # accept and drop, so connect_ex succeeds
            try:
                srv.accept()[0].close()
            except OSError:
                pass

    t = threading.Thread(target=fake_server, daemon=True)
    t.start()
    try:
        with mp.get_context("spawn").Pool(6) as pool:
            results = pool.map(_tab, [(str(sg.LOCK_DIR), port, str(counter))] * 6)
    finally:
        stop.set(); t.join(timeout=3)
        for srv in held:
            srv.close()
    starts = [line for line in counter.read_text().splitlines() if line]
    assert len(starts) == 1, f"the server was started {len(starts)} times (by pids {starts})"
    assert all(results), results
    print(f"start_once across 6 processes ok: 1 start, {sum(results)} of 6 saw the port open")


if __name__ == "__main__":
    test_mutual_exclusion()
    test_released_on_error()
    test_timeout_and_stale()
    test_start_once_across_processes()
    print("ALL PASSED")
