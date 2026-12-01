"""Home — card-style landing page.

Entry script for the app (launch.sh runs it). Shows one card per tool; each card
opens the matching page in pages/ in its own browser tab, so several tools can be used at once and Home
stays open. Purely navigation: no tool logic lives here.

Each tab is its own Streamlit session. Only Order Validation and Developer Console keep anything in the
session (the QA / UAT choice and the Salesforce "Connect" click), so those two ask for it again in a new tab.
"""

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from theme import apply_theme

st.set_page_config(page_title="Home · Rubrik", page_icon="🏠", layout="wide")


apply_theme("home")

# (icon, title, description, page file)
CARDS = [
    ("📋", "Order Validation",
     "Validate Salesforce orders against business rules, including booking line item checks",
     "pages/Order_Validation.py"),
    ("📄", "PO Processing Engine",
     "Edit a distributor purchase order and regenerate the PDF, optionally pre-filled from a Salesforce Quote",
     "pages/PO_Processing_Engine.py"),
    ("🔍", "SOQL Builder",
     "Build SOQL queries visually and run them against QA or UAT",
     "pages/SOQL_Builder.py"),
    ("📊", "Jira Dashboard",
     "Track boards, sprints, test cases and alerts from Jira in one dashboard",
     "pages/Jira_Dashboard.py"),
    ("🧾", "EDI Order Ops Tool",
     "Look up order and quote data through the local bridge for EDI order checks",
     "pages/EDI_Validator.py"),
    ("💻", "Developer Console",
     "Run Anonymous Apex and SOQL against QA/UAT, with confirmation for DML and a run history",
     "pages/Developer_Console.py"),
    ("🗂️", "PO Validation (PO only)",
     "Validate a distributor PO against the Salesforce quote with /pov and get an Excel report",
     "pages/PO_Validation_POV.py"),
    ("📨", "PO Validation (+ EDI 850)",
     "Validate a distributor PO, and its optional X12 850 .edi file, against the Salesforce quote with /pov_EDI and get an Excel report",
     "pages/PO_Validation_EDI.py"),
    ("📑", "PO Validation (+ JSON)",
     "Validate a distributor PO, and its optional JSON, against the Salesforce quote with /povAgent and get an Excel report",
     "pages/PO_Validation.py"),
    ("✉️", "Marketplace Email",
     "Build the /MarketPlaceAutomation command for AWS, GCP and Azure marketplace notification emails",
     "pages/Marketplace_Email.py"),
    ("🎉", "Go-Live Congrats",
     "Write a go-live congratulations message with a QA spotlight and post it to Slack with /go-live-congrats",
     "pages/Go_Live_Congrats.py"),
    ("📝", "BRD-Jira Validator",
     "Compare a BRD (Google Doc or Word file) against its linked Jira tickets and highlight mismatches",
     "pages/BRD_Jira_Validator.py"),
    ("🔬", "EDI 850 Analyzer",
     "Upload an X12 850 and read it segment by segment: position, required vs optional, and each element",
     "pages/EDI_Analyzer.py"),
]
COLUMNS = 3  # the width a card has in a row of three; a shorter row keeps that width and sits at the left

# The cards by what a person is trying to do: (group heading, card titles in display order).
# A group holds at most COLUMNS cards, so each group is one row.
GROUPS = [
    ("Validate an order", ["Order Validation", "EDI Order Ops Tool"]),
    ("Validate a purchase order", ["PO Validation (PO only)", "PO Validation (+ JSON)", "PO Validation (+ EDI 850)"]),
    ("Read and prepare documents", ["EDI 850 Analyzer", "PO Processing Engine", "BRD-Jira Validator"]),
    ("Salesforce and Jira", ["SOQL Builder", "Developer Console", "Jira Dashboard"]),
    ("Communicate", ["Marketplace Email", "Go-Live Congrats"]),
]

# Cards kept in CARDS and GROUPS (and their pages in pages/) but not drawn on Home. Hiding is only this set: to show a card
# again, remove its title here. The EDI 850 Analyzer is reached from the "EDI Analyzer" button on the EDI Distributors
# page (EDI Order Ops Tool), which opens it with the generated EDI already loaded.
HIDDEN_CARDS = {"EDI 850 Analyzer"}

st.markdown(
    '<div class="home-hero"><h1>What would you like to do?</h1>'
    "<p>Pick a tool below to get started</p></div>",
    unsafe_allow_html=True,
)

_by_title = {card[1]: card for card in CARDS}
assert sorted(t for _, ts in GROUPS for t in ts) == sorted(_by_title), "GROUPS must list every card exactly once"
assert all(len(ts) <= COLUMNS for _, ts in GROUPS), "a group is one row, so it holds at most COLUMNS cards"

# One continuous grid, COLUMNS cards per row, with no section headings. GROUPS still decides the ORDER of the cards (and
# stays in this file, with the headings in it, so the sections can be brought back by drawing them again); it is just
# flattened here. Hidden cards are skipped.
_visible = [_by_title[t] for _, titles in GROUPS for t in titles if t not in HIDDEN_CARDS]
_rows = [_visible[i:i + COLUMNS] for i in range(0, len(_visible), COLUMNS)]

for row in _rows:
    # Always COLUMNS columns, so a card is the same width in every row; a short last row leaves the right ones empty.
    cols = st.columns(COLUMNS)[:len(row)]
    for col, (icon, title, description, page) in zip(cols, row):
        with col:
            with st.container(border=True, key=f"home_card_{Path(page).stem}"):
                st.markdown(
                    f'<div class="home-card"><div class="home-card-icon">{icon}</div>'
                    f'<div><div class="home-card-title">{title}</div>'
                    f'<div class="home-card-desc">{description}</div></div></div>',
                    unsafe_allow_html=True,
                )
                # Hidden by CSS; the script below clicks it when the card is clicked.
                st.page_link(page, label=title)

# Open a card's page in a new tab when the card is clicked. The hidden page link's href is the page's real URL
# (for example "EDI_Analyzer"), and every page loads on its own, so a new tab needs nothing from Home.
# window.open is used rather than link.click(): Streamlit intercepts a click on its page links and navigates
# inside the current tab, which is what this replaces. Modified clicks (Cmd/Ctrl, middle) are left to the browser.
# The listener lives on the main page (window.parent), so it is replaced, not stacked, on reruns.
components.html(
    """
<script>
  (function () {
    var host;
    try { host = window.parent; host.document; } catch (e) { return; }
    if (host.__homeCardsHook) { host.document.removeEventListener("click", host.__homeCardsHook, true); }
    var hook = function (event) {
      var target = event.target;
      if (!target || !target.closest) { return; }
      var card = target.closest('[class*="st-key-home_card_"]');
      if (!card) { return; }
      var link = card.querySelector('[data-testid="stPageLink"] a');
      if (!link) { return; }
      // Always stop Streamlit's own in-tab navigation, including a click that landed on the link itself.
      event.preventDefault();
      event.stopPropagation();
      var url = new URL(link.getAttribute("href"), host.location.href).href;
      // One window per page: opening it again goes to the tab it already has, instead of opening a second one.
      var opened = host.open(url, "ovPage_" + new URL(url).pathname.replace(/[^A-Za-z0-9_]/g, "_"));
      if (opened) { try { opened.focus(); } catch (e) { /* the browser decides */ } }
      // A popup blocker can refuse window.open; fall back to the same tab so a click never does nothing.
      // This script runs in a sandboxed component iframe that may not navigate the page above it (that throws a
      // SecurityError), so click an anchor in the top document instead: a navigation by the page itself.
      if (!opened) {
        var go = host.document.createElement("a");
        go.href = url; go.target = "_self"; go.rel = "noopener"; go.style.display = "none";
        host.document.body.appendChild(go); go.click(); go.remove();
      }
    };
    host.__homeCardsHook = hook;
    host.document.addEventListener("click", hook, true);
  })();
</script>
""",
    height=0,
)
