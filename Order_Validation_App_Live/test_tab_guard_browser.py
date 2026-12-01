"""Real-browser checks that a tool page opens in only one tab at a time (tab_guard.py).

Starts its own Streamlit on a spare port and drives headless Google Chrome through the DevTools protocol, then stops both.
It never touches a running copy of the app. macOS with Google Chrome installed.

    /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_tab_guard_browser.py

Run it from a scratch copy of the app if you do not want its page visits added to the real Recent list.
Standard library only; the DevTools client is the one in test_home_newtab.py.
"""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tab_guard import ASK_MS  # noqa: E402
spec = importlib.util.spec_from_file_location("hn", HERE / "test_home_newtab.py")
hn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hn)

APP_PORT = int(os.environ.get("GUARD_TEST_PORT", "8611"))
CDP_PORT = int(os.environ.get("GUARD_TEST_CDP_PORT", "9411"))
APP = f"http://localhost:{APP_PORT}/"
FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(name)


def cdp_json(path, method="GET"):
    req = urllib.request.Request(f"http://127.0.0.1:{CDP_PORT}{path}", method=method)
    return urllib.request.urlopen(req).read().decode()


def tabs():
    return [t for t in json.loads(cdp_json("/json")) if t["type"] == "page"]


def new_tab(url):
    tab = json.loads(cdp_json("/json/new?" + url, "PUT"))
    w = hn.CDP(tab["webSocketDebuggerUrl"])
    w.call("Page.enable")
    w.call("Runtime.enable")
    return tab, w


def wait_for(w, js, secs=60):
    for _ in range(int(secs * 2)):
        try:
            if w.ev(js):
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


READY = "!!document.querySelector('[data-testid=\"stApp\"]') && !!document.querySelector('[data-testid=\"stSidebar\"]')"
BLOCKED = "!!document.querySelector('[data-ov-tab-guard]')"
NOT_BLOCKED = "!document.querySelector('[data-ov-tab-guard]')"


def settle(w, secs=60):
    """The page has rendered and the guard has had time to ask and be answered."""
    ok = wait_for(w, READY, secs)
    time.sleep(1.5)
    return ok


def run():
    app = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "Home.py", "--server.port", str(APP_PORT), "--server.headless", "true",
         "--server.enableCORS", "false", "--server.enableXsrfProtection", "false", "--browser.gatherUsageStats", "false"],
        cwd=str(HERE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    chrome = None
    try:
        for _ in range(60):
            if hn.port_open(APP_PORT):
                break
            time.sleep(0.5)
        else:
            print("FAIL: the scratch app did not start")
            return 1
        chrome = subprocess.Popen(
            [hn.CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={tempfile.mkdtemp()}",
             "--no-first-run", "--disable-gpu", "--window-size=1300,900", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                tabs()[0]
                break
            except Exception:
                time.sleep(0.5)

        # 1) the first tab on a page works normally
        t1, w1 = new_tab(APP + "Marketplace_Email")
        check("the first tab on a page loads", settle(w1))
        check("the first tab has no notice", w1.ev(NOT_BLOCKED))

        # 2) a second tab on the same page is blocked
        t2, w2 = new_tab(APP + "Marketplace_Email")
        settle(w2)
        check("a second tab on the same page is blocked", wait_for(w2, BLOCKED, 10))
        check("the notice names the page", "Marketplace Email" in (w2.ev("document.querySelector('[data-ov-tab-guard] h1').textContent") or ""))
        check("the first tab is still not blocked", w1.ev(NOT_BLOCKED))

        # 3) a different page is not blocked, even while the first is open
        t3, w3 = new_tab(APP + "EDI_Analyzer")
        check("a different page loads", settle(w3))
        check("a different page is not blocked", w3.ev(NOT_BLOCKED))
        # and Home is never guarded, however many tabs
        h1, wh1 = new_tab(APP)
        h2, wh2 = new_tab(APP)
        settle(wh1)
        settle(wh2)
        check("Home can be open in two tabs", wh1.ev(NOT_BLOCKED) and wh2.ev(NOT_BLOCKED))

        # 4) closing the first tab frees the page: the blocked tab releases itself
        # It must be quick: a closed tab says goodbye, so the other is freed at once. If it only came from the heartbeat
        # timing out (LOST_MS, about 6.5 s) this check would fail, so it tells the goodbye apart from the timeout.
        cdp_json(f"/json/close/{t1['id']}")
        check("closing the first tab frees the blocked one at once", wait_for(w2, NOT_BLOCKED, 3))

        # 5) after it is freed, a third tab on that page is blocked by the one that took over
        t4, w4 = new_tab(APP + "Marketplace_Email")
        settle(w4)
        check("the tab that took over now holds the page", wait_for(w4, BLOCKED, 10))

        # 6) a holder that dies without saying goodbye (a crash) frees the page after the timeout
        # From every other tab's point of view a crashed or killed tab is one that never sends anything again: no beat, no
        # answer, no goodbye. So silence this holder's channel (the tab itself stays open) and let the timeout do the work.
        w2.ev("BroadcastChannel.prototype.postMessage = function () {}; 0")
        freed = wait_for(w4, NOT_BLOCKED, 25)
        check("a holder that went silent frees the page by itself", freed)

        # 7) two tabs that start at the same moment: exactly one holds the page.
        # Tabs opened one after another are not a race (the second asks after the first already holds the page), so the
        # tie-break is never needed. To really start both at once, each tab holds back its "ask" message until released,
        # so both are fully loaded and waiting; then both are released together and both hear silence.
        for t in tabs():
            if t["url"].rstrip("/").endswith("Developer_Console"):
                cdp_json(f"/json/close/{t['id']}")
        # The guard asks and then starts a timer (the ask window) in the same breath, so the test holds both together:
        # the "ask" message, and the timer that follows it. Released, both go out at once, as on a real simultaneous start.
        hold = ("(function () { var send = BroadcastChannel.prototype.postMessage; var wait = window.setTimeout; var held = [];"
                " window.__release = function () { window.__open = true; held.splice(0).forEach(function (f) { f(); }); };"
                " BroadcastChannel.prototype.postMessage = function (m) { var ch = this;"
                " if (!window.__open && m && m.type === 'ask') { window.__armed = true; held.push(function () { send.call(ch, m); }); }"
                " else { send.call(this, m); } };"
                " window.setTimeout = function (fn, ms) { var a = arguments;"
                " if (!window.__open && window.__armed && ms === " + str(ASK_MS) + ") { held.push(function () { wait.apply(window, a); }); return 0; }"
                " return wait.apply(window, a); }; })();")
        racers = []
        for _ in range(2):
            tab = json.loads(cdp_json("/json/new?about:blank", "PUT"))
            w = hn.CDP(tab["webSocketDebuggerUrl"])
            w.call("Page.enable")
            w.call("Runtime.enable")
            w.call("Page.addScriptToEvaluateOnNewDocument", source=hold)
            w.call("Page.navigate", url=APP + "Developer_Console")
            racers.append(w)
        loaded = [wait_for(w, READY, 60) and wait_for(w, "typeof window.__release === 'function'", 10) for w in racers]
        check("both racing tabs are loaded and holding", all(loaded))
        time.sleep(0.5)
        for w in racers:                                   # released one straight after the other: well inside the 450 ms ask window
            w.ev("window.__release(); 0")
        time.sleep(4)
        blocked = [bool(w.ev(BLOCKED)) for w in racers]
        check("two tabs that start together: exactly one is blocked", sorted(blocked) == [False, True], str(blocked))
        # 8) window names. A tab keeps its name when it is navigated to another page, so the name must always match the
        # page the tab is on: a holder carries its page's name, a blocked tab and a Home tab must not carry a tool's.
        for t in tabs():
            if t["url"].rstrip("/").endswith(("Marketplace_Email", "EDI_Analyzer", "Developer_Console")):
                cdp_json(f"/json/close/{t['id']}")
        time.sleep(1)
        holder_tab, wh = new_tab(APP + "Marketplace_Email")
        settle(wh)
        check("a tab that holds a page carries that page's window name", wh.ev("window.name") == "ovPage__Marketplace_Email", repr(wh.ev("window.name")))
        dup_tab, wd = new_tab(APP + "Marketplace_Email")
        settle(wd)
        wait_for(wd, BLOCKED, 10)
        check("a blocked duplicate carries no page name", wd.ev("window.name") == "", repr(wd.ev("window.name")))
        # a tab that held one page and is sent to another that is already held must not keep the first page's name
        moved_tab, wm = new_tab(APP + "EDI_Analyzer")
        settle(wm)
        other_tab, wo = new_tab(APP + "Developer_Console")
        settle(wo)
        wm.call("Page.navigate", url=APP + "Developer_Console")        # Developer_Console is already held by the other tab
        settle(wm)
        wait_for(wm, BLOCKED, 10)
        check("a tab moved onto an already-held page drops its old page's name", wm.ev("window.name") == "", repr(wm.ev("window.name")))
        # a tab that held a tool page and is sent Home becomes the Home window, not a tool's
        wo.call("Page.navigate", url=APP)
        wait_for(wo, "document.querySelectorAll('[class*=\"st-key-home_card_\"]').length >= 10", 60)
        time.sleep(1.5)
        check("a tab sent from a tool page to Home becomes the Home window", wo.ev("window.name") == "ovHome", repr(wo.ev("window.name")))
    finally:
        if chrome:
            chrome.terminate()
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
