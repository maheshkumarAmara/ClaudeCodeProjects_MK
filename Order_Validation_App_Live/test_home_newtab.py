"""Real-browser checks that every tool opens in its own tab (Home tiles, sidebar Recent links, and the Home link).

Starts its own Streamlit on a spare port and drives headless Google Chrome through the DevTools protocol, then stops
both. It never touches a running copy of the app. macOS with Google Chrome installed.

    /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_home_newtab.py

Standard library only. The DevTools websocket is spoken by hand, so there is nothing to install.
"""

import base64
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
APP_PORT = int(os.environ.get("HOME_TEST_PORT", "8597"))
CDP_PORT = int(os.environ.get("HOME_TEST_CDP_PORT", "9351"))
APP = f"http://localhost:{APP_PORT}/"


# ── a minimal DevTools client ─────────────────────────────────────────────────
class CDP:
    def __init__(self, url):
        rest = url[5:]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.s = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(1)
        self.n = 0

    def _send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        head = bytearray([0x81])
        if len(data) < 126:
            head.append(0x80 | len(data))
        elif len(data) < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", len(data))
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", len(data))
        self.s.sendall(bytes(head) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _recv(self):
        def rd(n):
            b = b""
            while len(b) < n:
                c = self.s.recv(n - len(b))
                if not c:
                    raise EOFError
                b += c
            return b
        msg = b""
        while True:
            h = rd(2)
            fin, ln = h[0] & 0x80, h[1] & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", rd(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", rd(8))[0]
            msg += rd(ln)
            if fin:
                return json.loads(msg)

    def call(self, method, **params):
        self.n += 1
        i = self.n
        self._send({"id": i, "method": method, "params": params})
        while True:
            r = self._recv()
            if r.get("id") == i:
                if "error" in r:
                    raise RuntimeError(r["error"])
                return r.get("result", {})

    def ev(self, js):
        return self.call("Runtime.evaluate", expression=js, returnByValue=True, awaitPromise=True,
                         userGesture=True).get("result", {}).get("value")


# ── the checks ────────────────────────────────────────────────────────────────
FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(name)


def port_open(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run():
    if not Path(CHROME).exists():
        print("SKIP: Google Chrome is not installed at", CHROME)
        return 0
    for port in (APP_PORT, CDP_PORT):
        if port_open(port):
            print(f"STOP: port {port} is already in use; set HOME_TEST_PORT / HOME_TEST_CDP_PORT to free ports")
            return 2

    app = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "Home.py", "--server.port", str(APP_PORT), "--server.headless", "true",
         "--server.enableCORS", "false", "--server.enableXsrfProtection", "false", "--browser.gatherUsageStats", "false"],
        cwd=str(HERE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    chrome = None
    try:
        for _ in range(60):
            if port_open(APP_PORT):
                break
            time.sleep(0.5)
        else:
            print("FAIL: the scratch app did not start")
            return 1

        chrome = subprocess.Popen(
            [CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={tempfile.mkdtemp()}",
             "--no-first-run", "--disable-gpu", "--window-size=1500,1100", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def tabs():
            return [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json")) if t["type"] == "page"]

        for _ in range(60):
            try:
                first = tabs()[0]
                break
            except Exception:
                time.sleep(0.5)
        w = CDP(first["webSocketDebuggerUrl"])
        w.call("Page.enable")
        w.call("Runtime.enable")

        def wait_for(js, secs=60):
            for _ in range(secs):
                if w.ev(js):
                    return True
                time.sleep(1)
            return False

        def click(selector):
            pos = w.ev("(() => { const c = document.querySelector(%s); if (!c) return null; c.scrollIntoView({block: 'center'}); "
                       "const r = c.getBoundingClientRect(); return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2}); })()"
                       % json.dumps(selector))
            if not pos:
                return False
            pos = json.loads(pos)
            for typ in ("mousePressed", "mouseReleased"):
                w.call("Input.dispatchMouseEvent", type=typ, x=pos["x"], y=pos["y"], button="left", clickCount=1)
            time.sleep(3)
            return True

        def path():
            return w.ev("location.pathname")

        # ── Home tiles ──
        w.call("Page.navigate", url=APP)
        check("Home renders its 12 tiles (EDI 850 Analyzer is hidden, System Health is removed)", wait_for("document.querySelectorAll('[class*=\"st-key-home_card_\"]').length >= 12"))
        check("the hidden EDI 850 Analyzer tile is not on Home", w.ev("document.querySelectorAll('.st-key-home_card_EDI_Analyzer').length") == 0)
        time.sleep(3)
        for i, name in enumerate(["PO_Processing_Engine", "EDI_Validator", "Order_Validation"], start=2):
            click(f".st-key-home_card_{name}")
            check(f"tile {name} opens a new tab", len(tabs()) == i, f"{len(tabs())} tabs")
        check("Home is still open", any(t["url"].rstrip("/") == APP.rstrip("/") for t in tabs()))
        check("the opened tabs are the right pages",
              {t["url"].rstrip("/").split("/")[-1] for t in tabs()} >= {"PO_Processing_Engine", "EDI_Validator", "Order_Validation"})

        # a tile click with popups blocked still reaches the page, in the same tab
        w.call("Page.navigate", url=APP)
        wait_for("document.querySelectorAll('[class*=\"st-key-home_card_\"]').length >= 12")
        time.sleep(3)
        w.ev("window.open = function () { return null; }; 0")
        click(".st-key-home_card_Developer_Console")
        time.sleep(2)
        check("tile with popups blocked still goes to the page", path() == "/Developer_Console", path())

        # ── sidebar: Recent links and the Home link, on a tool page ──
        # The working tab goes to a page that no other tab has open: a page is held to one tab, so a second tab on the
        # same page would be covered by the "already open" notice and its links could not be clicked.
        WORK = "Marketplace_Email"
        w.call("Page.navigate", url=APP + WORK)
        check("tool page has a sidebar with Recent links and a Home link",
              wait_for("!!document.querySelector('.st-key-back_home a') && document.querySelectorAll('.st-key-recent_tools a').length >= 2"))
        time.sleep(2)
        recent = json.loads(w.ev("JSON.stringify([].slice.call(document.querySelectorAll('.st-key-recent_tools a')).map(function (a) { return a.getAttribute('href'); }))"))

        def open_pages():
            return {t["url"].rstrip("/").split("/")[-1] for t in tabs()}

        # A page opens in one tab. Pick a Recent link whose page is not open anywhere (it must open one new tab) and one
        # whose page the Home tiles opened earlier (it must go to that tab, not open another).
        not_open = next(r for r in recent if r != WORK and r not in open_pages())
        already_open = next(r for r in recent if r in ("EDI_Validator", "Order_Validation"))
        target = not_open
        base = len(tabs())

        click(f'.st-key-recent_tools a[href="{not_open}"]')
        t1 = tabs()
        check("a Recent link to a page that is not open opens a new tab", len(t1) == base + 1, f"{base} -> {len(t1)}")
        check("the tool tab stays where it was", any(t["url"].rstrip("/").endswith(WORK) for t in t1))
        check("the new tab is the linked page", any(t["url"].rstrip("/").endswith(not_open) for t in t1), not_open)

        n = len(tabs())
        click(".st-key-back_home a")
        homes = [t for t in tabs() if t["url"].rstrip("/") == APP.rstrip("/")]
        check("the Home link opens Home", len(tabs()) == n + 1 and len(homes) == 1, f"{n} -> {len(tabs())}, home tabs = {len(homes)}")
        n = len(tabs())
        click(".st-key-back_home a")
        homes = [t for t in tabs() if t["url"].rstrip("/") == APP.rstrip("/")]
        check("a second Home click reuses that tab", len(tabs()) == n and len(homes) == 1, f"{n} -> {len(tabs())}")

        # A page opens in one tab: a link to a page that is already open goes to that tab instead of opening another.
        n = len(tabs())
        click(f'.st-key-recent_tools a[href="{already_open}"]')
        check("a Recent link reuses the tab its page already has", len(tabs()) == n, f"{already_open}: {n} -> {len(tabs())}")
        n = len(tabs())
        click(f'.st-key-recent_tools a[href="{not_open}"]')
        check("and so does a second click on the page it just opened", len(tabs()) == n, f"{not_open}: {n} -> {len(tabs())}")

        # popups blocked on the sidebar: the click still goes there, in this tab
        w.ev("window.open = function () { return null; }; 0")
        before = path()
        click(f'.st-key-recent_tools a[href="{target}"]')
        time.sleep(2)
        check("a Recent link with popups blocked still goes to the page", path() == "/" + target, f"{before} -> {path()}")

        # ── every tool opens cold as a first page ──
        pages = ["EDI_Analyzer", "EDI_Validator", "Order_Validation", "Developer_Console", "PO_Validation_POV",
                 "Marketplace_Email", "Go_Live_Congrats", "PO_Validation", "PO_Validation_EDI"]
        bad = []
        for p in pages:
            w.call("Page.navigate", url=APP + p)
            ok = wait_for("!!document.querySelector('[data-testid=\"stApp\"]') && document.title.length > 0 && "
                          "document.querySelector('[data-testid=\"stSidebar\"]') !== null && "
                          "document.querySelectorAll('[data-testid=\"stException\"]').length === 0", 40)
            if not ok:
                bad.append(p)
        check("these tools load as a first page, with no error", not bad, "failed: " + ", ".join(bad) if bad else f"{len(pages)} pages")
    finally:
        if chrome:
            chrome.terminate()
        # Stop the scratch app and everything it started. It can take a while to exit, so after a grace period it is
        # killed outright; cleanup must never raise, or it would hide the result of the checks above.
        try:
            os.killpg(os.getpgid(app.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            app.wait(timeout=20)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(app.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            app.wait(timeout=10)

    print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nALL PASSED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(run())
