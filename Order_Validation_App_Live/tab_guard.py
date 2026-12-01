"""One open tab per tool page.

A tool page that is already open in one browser tab is not usable in a second one: the second tab shows a notice instead.
When the first tab is closed, the page is free again. Home is left out, because it is the launcher.

How it works, all in the browser (no server, no files):

  * Every tab of a page listens on a BroadcastChannel named for that page. Tabs of the same browser share it.
  * A tab that has just opened asks "is this page open?". If a tab that already holds the page answers within ASK_MS,
    the new tab is the duplicate. If nobody answers, it holds the page and answers the next tab that asks.
  * Two tabs opened at the same moment both hear silence. Each announces itself with a random id, and the one with the
    lower id keeps the page, so exactly one wins.
  * The holder re-announces every BEAT_MS. A tab that crashed (and so could not say goodbye) stops beating, and a
    duplicate's notice clears itself once the holder has been silent for LOST_MS: the page is then free to use.
  * A tab that is closed or navigates away says so (pagehide), so the other tab is released at once.

The script lives here, apart from theme.py, so its timings and its wording can be checked without Streamlit.
"""

import json

ASK_MS = 450      # how long a new tab waits for an existing tab to answer
BEAT_MS = 2000    # how often the holder says it is still there
LOST_MS = 6500    # how long a silent holder is trusted before the duplicate is released

# The pages that are held to one tab each, by the key apply_theme() is given. Not "home".
GUARDED = {
    "main", "po", "edi", "marketplace", "golive", "soql", "jira", "brd", "devconsole",
    "povalidation", "povedi", "pov", "edianalyzer",
}


def is_guarded(page: str) -> bool:
    return page in GUARDED


# Home is not held to one tab, but it must own its window name. A tab keeps its name when it is navigated from one page
# to another, so a tab that was a tool page and is then sent Home would keep answering to that tool's name, and the next
# "open that tool" would navigate this Home tab into it. "ovHome" is the name the "← Home" link opens Home under.
HOME_SCRIPT = """
<script>
  (function () {
    try { window.parent.name = "ovHome"; } catch (e) { /* the browser will not let the name be set */ }
  })();
</script>
"""


def script(page: str, title: str) -> str:
    """The <script> for one page. `page` names the channel; `title` is shown in the notice."""
    return _TEMPLATE.replace("__PAGE__", json.dumps(page).replace("<", "\\u003c")) \
                    .replace("__TITLE__", json.dumps(title).replace("<", "\\u003c")) \
                    .replace("__ASK__", str(ASK_MS)).replace("__BEAT__", str(BEAT_MS)).replace("__LOST__", str(LOST_MS))


_TEMPLATE = """
<script>
  (function () {
    var host;
    try { host = window.parent; host.document; } catch (e) { return; }
    if (typeof host.BroadcastChannel !== "function") { return; }      // an old browser: no guard, the tool just works

    var PAGE = __PAGE__, TITLE = __TITLE__;
    var ASK = __ASK__, BEAT = __BEAT__, LOST = __LOST__;

    // A rerun of the script (Streamlit reruns on every click) must not start a second guard in the same tab.
    if (host.__ovTabGuard && host.__ovTabGuard.page === PAGE) { return; }
    if (host.__ovTabGuard) { host.__ovTabGuard.stop(); }

    // Give this tab the window name that Home and the sidebar open the page under. A tab that was opened some other way
    // (a typed address, a bookmark, a duplicated tab) has no name, so a later "open this page" could not find it and would
    // open a second tab; with the name set, it finds this one and goes to it. Only a tab that holds the page is named, below.
    var winName = "ovPage_" + host.location.pathname.replace(/[^A-Za-z0-9_]/g, "_");

    var id = Math.random().toString(36).slice(2) + Date.now().toString(36);
    var ch = new host.BroadcastChannel("ov-tab-" + PAGE);
    var holder = false, blocked = false, lastHeard = 0, beat = null, watch = null, veil = null;

    function say(type) { try { ch.postMessage({ type: type, id: id }); } catch (e) { /* the channel is closed */ } }

    function block() {
      if (blocked) { return; }
      blocked = true;
      // A blocked tab holds nothing, so it carries no page name. A tab keeps its name when it is navigated from one page
      // to another, so without this a blocked tab could still answer to the name of the page it used to be on, and a
      // later "open that page" would navigate this tab instead of opening (or finding) the real one.
      try { host.name = ""; } catch (e) { /* the browser will not let the name be changed */ }
      veil = host.document.createElement("div");
      veil.setAttribute("data-ov-tab-guard", "1");
      veil.setAttribute("role", "alertdialog");
      veil.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#0b1624;color:#e8f4fc;display:flex;" +
        "flex-direction:column;align-items:center;justify-content:center;gap:1rem;text-align:center;padding:0 1.5rem;" +
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";
      veil.innerHTML =
        '<div style="font-size:2.2rem">&#128274;</div>' +
        '<h1 style="margin:0;font-size:1.4rem;font-weight:700;color:#e8f4fc"></h1>' +
        '<p style="margin:0;max-width:32rem;line-height:1.5;color:#9db9cc">This page is already open in another tab. ' +
        'Use that tab, or close it and this one opens by itself.</p>' +
        '<button type="button" style="margin-top:.4rem;padding:.55rem 1.1rem;border-radius:8px;border:1px solid #7dd3fc;' +
        'background:transparent;color:#e8f4fc;font-size:1rem;cursor:pointer">Close this tab</button>';
      veil.querySelector("h1").textContent = TITLE + " is already open";
      veil.querySelector("button").onclick = function () {
        host.close();                                                  // only works for a tab a script opened
        veil.querySelector("p").textContent =
          "Your browser would not close this tab for me. Close it yourself, and use the tab that is already open.";
      };
      host.document.body.appendChild(veil);
      lastHeard = Date.now();
      watch = host.setInterval(function () {
        // The holder crashed or was killed without saying goodbye: release this tab.
        if (Date.now() - lastHeard > LOST) { release(); }
      }, 1000);
    }

    function release() {
      if (!blocked) { return; }
      blocked = false;
      if (veil && veil.parentNode) { veil.parentNode.removeChild(veil); }
      veil = null;
      host.clearInterval(watch);
      become();
    }

    function become() {
      holder = true;
      try { host.name = winName; } catch (e) { /* a browser that will not let the name be set: reuse just works less often */ }
      say("claim");
      beat = host.setInterval(function () { say("here"); }, BEAT);
    }

    ch.onmessage = function (e) {
      var m = e.data || {};
      if (m.id === id) { return; }
      if (m.type === "ask") {
        if (holder) { say("here"); }
      } else if (m.type === "here" || m.type === "claim") {
        if (blocked) { lastHeard = Date.now(); return; }
        // Another tab says it holds the page. If this one holds it too (both claimed before either heard the other),
        // the lower id keeps it and the higher id gives it up. This applies to a heartbeat as well as a claim, so two
        // holders are resolved at the next beat even if the claims themselves were missed.
        if (holder && m.id < id) { holder = false; host.clearInterval(beat); block(); }
        else if (!holder) { block(); }
      } else if (m.type === "bye") {
        if (blocked) { release(); }
      }
    };

    // On load: ask once. If a holder answers within ASK ms, "here" arrives and blocks this tab; else this tab holds it.
    say("ask");
    host.setTimeout(function () { if (!blocked) { become(); } }, ASK);

    function stop() {
      host.clearInterval(beat); host.clearInterval(watch);
      if (holder) { say("bye"); }
      try { ch.close(); } catch (e) { /* already closed */ }
      if (veil && veil.parentNode) { veil.parentNode.removeChild(veil); }
    }
    host.addEventListener("pagehide", function () { if (holder) { say("bye"); } });
    host.__ovTabGuard = { page: PAGE, stop: stop };
  })();
</script>
"""
