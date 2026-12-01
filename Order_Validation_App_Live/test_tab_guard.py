"""Checks for tab_guard.py: which pages are held to one tab, and that the generated script is sound.
The behaviour in a real browser (two tabs, a closed tab, a crashed one) is in test_tab_guard_browser.py.
Plain asserts: /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 test_tab_guard.py"""

import re

import tab_guard as tg
import theme

# ── which pages are guarded ───────────────────────────────────────────────────
assert "home" not in tg.GUARDED, "Home is the launcher and stays open in as many tabs as you like"
assert tg.is_guarded("pov") and not tg.is_guarded("home") and not tg.is_guarded("nope")
# apply_theme asks RECENT_TOOLS for the page's title, so every guarded page must be in it or that page would crash
assert tg.GUARDED <= set(theme.RECENT_TOOLS), sorted(tg.GUARDED - set(theme.RECENT_TOOLS))
# and every tool page except Home is guarded: a new page added to the registry must not silently escape the rule
assert set(theme.RECENT_TOOLS) == tg.GUARDED, sorted(set(theme.RECENT_TOOLS) ^ tg.GUARDED)

# ── the timings make sense together ───────────────────────────────────────────
assert tg.ASK_MS < tg.BEAT_MS < tg.LOST_MS
assert tg.LOST_MS >= 3 * tg.BEAT_MS, "a holder must be able to miss two beats (a busy or throttled background tab) and still count"
assert tg.ASK_MS >= 200, "too short a wait and a busy holder would not answer in time"

# ── the generated script ──────────────────────────────────────────────────────
js = tg.script("pov", "PO Validation (PO only)")
assert js.strip().startswith("<script>") and js.strip().endswith("</script>")
assert 'var PAGE = "pov", TITLE = "PO Validation (PO only)";' in js
assert f"var ASK = {tg.ASK_MS}, BEAT = {tg.BEAT_MS}, LOST = {tg.LOST_MS};" in js
assert "__" not in re.sub(r"__ovTabGuard", "", js), "an unreplaced placeholder is left in the script"
assert 'new host.BroadcastChannel("ov-tab-" + PAGE)' in js
# each page has its own channel, so two different pages never block each other
assert tg.script("edianalyzer", "x") != js and '"edianalyzer"' in tg.script("edianalyzer", "x")
# an old browser without BroadcastChannel gets no guard rather than an error
assert 'typeof host.BroadcastChannel !== "function"' in js
# a tab says goodbye when it goes away, and the notice never reaches the holder itself
assert "pagehide" in js and '"bye"' in js

# a title that tries to close the script tag must not be able to
hostile = tg.script("pov", "</script><script>alert(1)//")
assert "</script><script>alert(1)" not in hostile
assert hostile.count("</script>") == 1
# the notice sets the title with textContent, not innerHTML, so even an unescaped title could not inject markup
assert 'querySelector("h1").textContent = TITLE' in js

# the page key is escaped the same way
assert "</script>" not in tg.script("x</script>", "t").replace("</script>", "", 1)

print("tab_guard: all checks passed")
