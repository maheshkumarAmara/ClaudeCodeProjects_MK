"""BRD-Jira Validator — embedded page.

Runs the BRD-Jira Validator (a FastAPI app in the bundled brd-jira-ui/ folder) as
its own local server and embeds it in an iframe, using the same idempotent
auto-start pattern as pages/Jira_Dashboard.py. Jira credentials are read from
brd-jira-ui/.env, falling back to jira-dashboard/.env; this page only checks
that one of them exists.
"""

import os
import socket
import subprocess
import sys
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server_guard import start_once  # noqa: E402
from theme import apply_theme  # noqa: E402

st.set_page_config(page_title="BRD-Jira Validator · Rubrik", page_icon="📝", layout="wide")

APP_ROOT = Path(__file__).resolve().parent.parent
BRD_DIR = APP_ROOT / "brd-jira-ui"
PORT = int(os.environ.get("BRD_JIRA_PORT", "8030"))
LOG_PATH = "/tmp/brd_jira_validator_server.log"


def _port_is_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _python() -> str:
    venv_python = BRD_DIR / "venv" / "bin" / "python"
    return str(venv_python) if venv_python.exists() else sys.executable


def _start_server() -> None:
    with open(LOG_PATH, "a", encoding="utf-8") as log_file:
        subprocess.Popen(
            [_python(), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
            cwd=str(BRD_DIR),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def _log_tail(lines: int = 30) -> str:
    try:
        return "\n".join(Path(LOG_PATH).read_text(encoding="utf-8").splitlines()[-lines:])
    except FileNotFoundError:
        return "(no log yet)"


apply_theme("brd")

st.caption(
    "Runs the BRD-Jira Validator as a local server bound to 127.0.0.1 only. "
    "Jira credentials are read from brd-jira-ui/.env, or jira-dashboard/.env if that is missing."
)

if not BRD_DIR.exists():
    st.error(f"brd-jira-ui not found at {BRD_DIR}")
else:
    if not (BRD_DIR / ".env").exists() and not (APP_ROOT / "jira-dashboard" / ".env").exists():
        st.warning("No .env found in brd-jira-ui/ or jira-dashboard/; the validator cannot connect to Jira without it.")

    server_url = f"http://127.0.0.1:{PORT}/"

    # One tab starts the server; a second tab opened at the same moment waits for it (see server_guard.py).
    start_once("brd_jira", lambda: _port_is_listening(PORT), _start_server, wait_seconds=10)

    if _port_is_listening(PORT):
        components.iframe(server_url, height=1100, scrolling=True)
    else:
        st.error("BRD-Jira Validator did not start in time. Recent log output:")
        st.code(_log_tail(), language="text")
