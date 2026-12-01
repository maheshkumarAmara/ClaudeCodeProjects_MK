"""A cross-process lock, so only one browser tab starts a tool's local server and writes shared files.

Every tab is its own Streamlit session, and several tabs can open the same tool at once. Two of them can both see
a tool's port free and both start its server, and two of them can both rewrite recent_tools.json. This is a lock
file taken with os.open(O_CREAT | O_EXCL), which is atomic, so exactly one process holds it at a time.

A holder that dies leaves its file behind, so a lock older than STALE_AFTER seconds is treated as abandoned and
taken over. Standard library only.
"""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path

LOCK_DIR = Path(os.environ.get("OV_LOCK_DIR", "/tmp"))
STALE_AFTER = 30.0     # seconds: a longer-held lock is assumed to belong to a dead process
POLL = 0.05


class LockTimeout(Exception):
    """The lock could not be taken in time."""


@contextlib.contextmanager
def file_lock(name: str, timeout: float = 15.0, stale_after: float = STALE_AFTER):
    """Hold the named lock for the with-block. Raises LockTimeout if it is not free within timeout seconds."""
    path = LOCK_DIR / f"ov_{name}.lock"
    deadline = time.monotonic() + timeout
    fd = None
    while fd is None:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > stale_after:
                    path.unlink()                 # abandoned by a process that died while holding it
                    continue
            except FileNotFoundError:
                continue                          # released between our open and our stat: try again at once
            if time.monotonic() > deadline:
                raise LockTimeout(f"could not take lock '{name}' within {timeout}s")
            time.sleep(POLL)
    try:
        yield
    finally:
        os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def start_once(name: str, port_is_listening, start, wait_seconds: float = 12.0, poll: float = 0.25) -> bool:
    """Make sure a tool's server is running on its port, starting it from at most one tab.

    port_is_listening() and start() are the page's own functions. The check and the start happen under one lock,
    so a second tab that arrives while the first is starting waits, then sees the port open and does not start
    another. Returns True when the port is listening at the end.
    """
    if port_is_listening():
        return True
    try:
        with file_lock(f"start_{name}", timeout=wait_seconds + 5):
            if not port_is_listening():
                start()
                deadline = time.monotonic() + wait_seconds
                while time.monotonic() < deadline and not port_is_listening():
                    time.sleep(poll)
    except LockTimeout:
        pass
    return port_is_listening()
