"""Shared dark theme for the Streamlit pages.

All page CSS lives here so it can be maintained in one place. Each page calls
apply_theme("<page>") right after st.set_page_config(); apply_theme must not run
before it, because set_page_config has to be the first Streamlit call.

The CSS for each page is the same as it was when it was inlined in that page:
  - "main"  : the Order Validation page (its own large stylesheet).
  - "home"  : the card landing page (Home.py).
  - "po", "soql", "edi" : the embed pages, assembled from the shared fragments
    below plus a few page-specific rules.
css_for(page) returns the stylesheet text without touching Streamlit.

  - "devconsole" : the Developer Console page: the "main" stylesheet plus a few
    rules for main-area secondary/download buttons.
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import tab_guard
from server_guard import LockTimeout, file_lock

# ── Shared fragments (used by the embed pages) ────────────────────────────────

CHROME_HIDE = """
#MainMenu { visibility: hidden; }
footer    { visibility: hidden; }
[data-testid="stDeployButton"] { display: none; }
"""

SCROLLBAR = """
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-track { background: rgba(255,255,255,0.04); border-radius: 4px; }
::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.18); border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.32); }
"""

BACKGROUND = """
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stAppViewBlockContainer"],
[data-testid="stHeader"],
[data-testid="stToolbar"],
header[data-testid="stHeader"],
.main .block-container {
    background: #0c1929 !important;
}
"""

# Near-full-width layout used by the pages that embed a local web app in an iframe.
PADDED_LAYOUT = """
.block-container,
[data-testid="stAppViewBlockContainer"] {
    padding-top: 1.5rem !important;
    padding-bottom: 0rem !important;
    padding-left: 0.6rem !important;
    padding-right: 0.6rem !important;
    max-width: 100% !important;
}
"""

IFRAME_ELEMENT_CONTAINER = """
[data-testid="stElementContainer"]:has(iframe) { margin-bottom: 0 !important; }
"""

HEADER_TOOLBAR_TEXT = """
[data-testid="stHeader"] * { color: #8ab4cc !important; }
[data-testid="stToolbar"] * { color: #8ab4cc !important; }
"""

MAIN_TEXT = """
.main, .main p, .main span, .main div,
.main label, .main .stMarkdown,
[data-testid="stMarkdownContainer"] { color: #c4daea !important; }
"""

MAIN_LINK = """
.main a { color: #7dd3fc !important; }
"""

def _sidebar_base(shadow: bool = False) -> str:
    # The main and SOQL pages add a box-shadow to the same rule; PO and EDI don't.
    shadow_decl = "\n    box-shadow: 3px 0 24px rgba(0,0,0,0.4);" if shadow else ""
    return f"""
section[data-testid="stSidebar"] {{
    background: #08111e !important;
    border-right: 1px solid rgba(255,255,255,0.07) !important;{shadow_decl}
}}
section[data-testid="stSidebar"] * {{ color: #b8d4e8 !important; }}
"""


SIDEBAR_BASE = _sidebar_base()
SIDEBAR_BASE_SHADOW = _sidebar_base(shadow=True)

ALERT_ERROR = """
[data-testid="stError"] {
    background: rgba(214,48,49,0.09) !important;
    border-radius: 10px; border-left: 3px solid #d63031; padding: 0.7rem 1rem;
}
"""

# ── Order Validation (main page) ──────────────────────────────────────────────

MAIN_CSS = r"""
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

/* ── Global reset ── */
html, body, [class*="css"] {
    font-family: 'Inter', 'Segoe UI', Arial, sans-serif;
    font-size: 14px;
    -webkit-font-smoothing: antialiased;
}
#MainMenu { visibility: hidden; }
footer    { visibility: hidden; }
[data-testid="stDeployButton"] { display: none; }

/* Custom scrollbar */
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-track { background: rgba(255,255,255,0.04); border-radius: 4px; }
::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.18); border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.32); }

/* ── Background ── */
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stAppViewBlockContainer"],
[data-testid="stHeader"],
[data-testid="stToolbar"],
header[data-testid="stHeader"],
.main .block-container {
    background: #0c1929 !important;
}
.main .block-container { padding-top: 1.2rem !important; max-width: 1440px; }

/* Top toolbar */
[data-testid="stHeader"] * { color: #8ab4cc !important; }
[data-testid="stToolbar"] * { color: #8ab4cc !important; }

/* Main content text */
.main, .main p, .main span, .main div,
.main label, .main .stMarkdown,
[data-testid="stMarkdownContainer"] { color: #c4daea !important; }

/* ── Sidebar ── */
section[data-testid="stSidebar"] {
    background: #08111e !important;
    border-right: 1px solid rgba(255,255,255,0.07) !important;
    box-shadow: 3px 0 24px rgba(0,0,0,0.4);
}
section[data-testid="stSidebar"] * { color: #b8d4e8 !important; }
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {
    color: #eaf3fb !important;
    letter-spacing: 0.2px;
    font-size: 0.95rem !important;
}
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] small,
section[data-testid="stSidebar"] .stCaption { color: #6a8fa8 !important; font-size: 0.79rem; }
section[data-testid="stSidebar"] [data-baseweb="select"] { border-radius: 8px !important; }
section[data-testid="stSidebar"] [data-baseweb="select"] * { color: #1a1a2e !important; }
section[data-testid="stSidebar"] code {
    color: #7dd3fc !important;
    background: rgba(125,211,252,0.1) !important;
    border-radius: 4px; padding: 2px 6px; font-size: 0.78rem;
}
section[data-testid="stSidebar"] .stButton > button {
    background: rgba(255,255,255,0.07);
    color: #d4e8f4 !important;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 8px;
    font-size: 0.83rem;
    font-weight: 500;
    transition: all 0.18s;
}
section[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(255,255,255,0.13);
    border-color: rgba(255,255,255,0.22);
}
section[data-testid="stSidebar"] [data-testid="stSuccess"] {
    background: rgba(0,184,148,0.10) !important;
    border: 1px solid rgba(0,184,148,0.3) !important;
    border-radius: 8px; padding: 0.5rem 0.75rem;
}
section[data-testid="stSidebar"] [data-testid="stWarning"] {
    background: rgba(253,203,110,0.10) !important;
    border: 1px solid rgba(253,203,110,0.3) !important;
    border-radius: 8px; padding: 0.5rem 0.75rem;
}
section[data-testid="stSidebar"] [data-testid="stCheckbox"] label {
    color: #b8d4e8 !important; font-size: 0.84rem;
}
/* sidebar brand strip */
.sidebar-brand {
    background: linear-gradient(135deg, #0d2240 0%, #0f3460 100%);
    margin: -1rem -1rem 1rem -1rem;
    padding: 1rem 1.2rem 0.9rem;
    border-bottom: 1px solid rgba(255,255,255,0.08);
}
.sidebar-brand-title {
    font-size: 0.95rem; font-weight: 700; color: #ffffff !important;
    letter-spacing: 0.4px; margin: 0;
}
.sidebar-brand-sub {
    font-size: 0.72rem; color: #5b87a8 !important; margin: 0.15rem 0 0;
}
/* sidebar section label */
.sidebar-section-label {
    font-size: 0.7rem; font-weight: 600; letter-spacing: 0.8px;
    text-transform: uppercase; color: #3d6680 !important;
    margin: 0.8rem 0 0.35rem;
}

/* ── App header ── */
.app-header {
    background: linear-gradient(135deg, #091d36 0%, #0d2a50 55%, #0e3868 100%);
    padding: 1.25rem 1.8rem;
    border-radius: 14px;
    margin-bottom: 1.4rem;
    box-shadow: 0 6px 28px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.07);
    display: flex; align-items: center; gap: 1.2rem;
}
.app-header-icon {
    width: 48px; height: 48px; flex-shrink: 0;
    background: linear-gradient(135deg, #0d5fa3 0%, #0984e3 100%);
    border-radius: 12px;
    display: flex; align-items: center; justify-content: center;
    font-size: 1.5rem;
    box-shadow: 0 4px 16px rgba(9,132,227,0.35);
}
.app-header-text { flex: 1; min-width: 0; }
.app-header-text h1 {
    color: #f0f8ff !important; margin: 0;
    font-size: 1.35rem; font-weight: 700; letter-spacing: 0.2px; line-height: 1.2;
}
.app-header-text p {
    color: #6a9abb !important; margin: 0.25rem 0 0;
    font-size: 0.8rem; font-weight: 400;
}
.app-header-tags { display: flex; gap: 0.5rem; flex-wrap: wrap; flex-shrink: 0; }
.app-tag {
    background: rgba(255,255,255,0.07);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 20px; padding: 0.2rem 0.75rem;
    font-size: 0.72rem; color: #88b8d4 !important; font-weight: 500; letter-spacing: 0.3px;
    white-space: nowrap;
}

/* ── Section headings ── */
h2 { color: #dceef8 !important; font-size: 1.1rem !important; font-weight: 600 !important; }
h3 {
    color: #dceef8 !important;
    font-size: 1rem !important;
    font-weight: 600 !important;
    padding-bottom: 0.35rem;
    border-bottom: 1px solid rgba(255,255,255,0.09);
    margin-bottom: 0.75rem;
}
h4 { color: #6fa8c8 !important; font-size: 0.9rem !important; font-weight: 600 !important; }

/* ── Caption / small text ── */
.stCaption, small,
[data-testid="stCaptionContainer"] p { color: #4d7a96 !important; font-size: 0.78rem; }

/* ── Input fields ── */
[data-testid="stTextInput"] input,
[data-testid="stDateInput"] input {
    background: #12263e !important;
    border: 1px solid rgba(255,255,255,0.13) !important;
    color: #dceef8 !important;
    border-radius: 9px;
    font-size: 0.88rem;
    transition: border-color 0.18s, box-shadow 0.18s;
}
[data-testid="stTextArea"] textarea {
    background: #12263e !important;
    border: 1px solid rgba(255,255,255,0.13) !important;
    color: #dceef8 !important;
    border-radius: 10px;
    font-size: 0.88rem;
    line-height: 1.55;
    transition: border-color 0.18s, box-shadow 0.18s;
}
[data-testid="stTextInput"] input:focus,
[data-testid="stTextArea"] textarea:focus {
    border-color: rgba(9,132,227,0.7) !important;
    box-shadow: 0 0 0 3px rgba(9,132,227,0.12) !important;
    outline: none;
}
[data-testid="stTextInput"] input::placeholder,
[data-testid="stTextArea"] textarea::placeholder { color: #2e5470 !important; font-size: 0.83rem; }
[data-testid="stTextInput"] label,
[data-testid="stDateInput"] label,
[data-testid="stSelectbox"] label,
[data-testid="stTextArea"] label {
    color: #6a9abb !important; font-weight: 600; font-size: 0.8rem;
    text-transform: uppercase; letter-spacing: 0.5px;
}
[data-baseweb="select"] { background: #12263e !important; border-radius: 9px; }
[data-baseweb="select"] * { color: #dceef8 !important; }
[data-baseweb="select"] [class*="placeholder"] { color: #2e5470 !important; }

/* ── Primary button ── */
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #0c55a0 0%, #0984e3 100%);
    color: #ffffff !important;
    border: none;
    border-radius: 10px;
    padding: 0.6rem 2.5rem;
    font-weight: 600; font-size: 0.92rem; letter-spacing: 0.3px;
    box-shadow: 0 4px 18px rgba(9,132,227,0.38);
    transition: all 0.2s ease;
}
.stButton > button[kind="primary"]:hover {
    background: linear-gradient(135deg, #1065b4 0%, #1a95f5 100%);
    transform: translateY(-2px);
    box-shadow: 0 8px 26px rgba(9,132,227,0.48);
}
.stButton > button[kind="primary"]:active { transform: translateY(0); }
.stButton > button[kind="primary"]:disabled {
    background: #182c3e; color: #2e5470 !important;
    box-shadow: none; transform: none; cursor: not-allowed;
}

/* ── Dividers ── */
hr { border: none; border-top: 1px solid rgba(255,255,255,0.07); margin: 1.2rem 0; }

/* ── Alert boxes ── */
[data-testid="stInfo"] {
    background: rgba(9,132,227,0.09) !important;
    border-radius: 10px; border-left: 3px solid #0984e3; padding: 0.7rem 1rem;
}
[data-testid="stSuccess"] {
    background: rgba(0,184,148,0.09) !important;
    border-radius: 10px; border-left: 3px solid #00b894; padding: 0.7rem 1rem;
}
[data-testid="stWarning"] {
    background: rgba(253,203,110,0.09) !important;
    border-radius: 10px; border-left: 3px solid #fdcb6e; padding: 0.7rem 1rem;
}
[data-testid="stError"] {
    background: rgba(214,48,49,0.09) !important;
    border-radius: 10px; border-left: 3px solid #d63031; padding: 0.7rem 1rem;
}

/* ── Expander ── */
details {
    background: rgba(255,255,255,0.025) !important;
    border-radius: 11px !important;
    border: 1px solid rgba(255,255,255,0.08) !important;
    margin-bottom: 0.55rem;
    transition: border-color 0.18s;
}
details:hover { border-color: rgba(255,255,255,0.14) !important; }
details[open] { border-color: rgba(9,132,227,0.22) !important; }
details > div, details > div > div,
[data-testid="stExpander"] > div { background: transparent !important; }
summary {
    font-weight: 600; color: #c4daea !important;
    padding: 0.72rem 1rem; font-size: 0.88rem;
    cursor: pointer; letter-spacing: 0.15px; user-select: none;
}
summary:hover { color: #f0f8ff !important; }

/* ── Toggle ── */
[data-testid="stToggle"] label { color: #b0cfe4 !important; font-weight: 500; font-size: 0.87rem; }

/* ── Checkbox ── */
[data-testid="stCheckbox"] label { color: #b0cfe4 !important; font-size: 0.86rem; }

/* ── Tabs (order tabs for multi-order) ── */
[data-testid="stTabs"] [data-baseweb="tab-list"] { background: transparent !important; gap: 0.2rem; }
[data-testid="stTabs"] [data-baseweb="tab"] {
    color: #527a96 !important;
    background: transparent !important;
    border-radius: 8px 8px 0 0;
    font-size: 0.84rem; font-weight: 500;
    padding: 0.5rem 1rem;
    transition: all 0.16s;
}
[data-testid="stTabs"] [data-baseweb="tab"]:hover {
    color: #c4daea !important;
    background: rgba(255,255,255,0.04) !important;
}
[data-testid="stTabs"] [aria-selected="true"] {
    color: #f0f8ff !important;
    background: rgba(9,132,227,0.10) !important;
    border-bottom: 2px solid #0984e3 !important;
    font-weight: 600;
}
[data-testid="stTabs"] [data-baseweb="tab-panel"] { padding-top: 0.8rem; }

/* ── Code blocks ── */
[data-testid="stCode"],
[data-testid="stCode"] > div {
    background: #091d36 !important;
    border-radius: 10px !important;
    border: 1px solid rgba(255,255,255,0.07) !important;
}
[data-testid="stCode"] pre {
    background: #091d36 !important; color: #a8cce0 !important;
    font-family: 'Fira Code','Cascadia Code',Consolas,monospace !important;
    font-size: 0.82rem !important; line-height: 1.65 !important;
}
code {
    background: rgba(9,132,227,0.12) !important;
    color: #7dd3fc !important;
    border-radius: 4px !important; padding: 2px 6px !important; font-size: 0.83em !important;
}

/* ── Spinner ── */
[data-testid="stSpinner"] { color: #0984e3 !important; }

/* ── File uploader ── */
[data-testid="stFileUploader"] {
    background: rgba(255,255,255,0.025) !important;
    border-radius: 10px !important;
    border: 1px dashed rgba(255,255,255,0.15) !important;
    padding: 0.4rem;
}
[data-testid="stFileUploader"]:hover { border-color: rgba(9,132,227,0.4) !important; }

/* ── Dataframe ── */
[data-testid="stDataFrame"] {
    border-radius: 10px !important;
    overflow: hidden !important;
    border: 1px solid rgba(255,255,255,0.08) !important;
    box-shadow: 0 2px 12px rgba(0,0,0,0.25);
}

/* ── Dropdown ── */
[data-baseweb="popover"] {
    background: #12263e !important;
    border-radius: 10px !important;
    border: 1px solid rgba(255,255,255,0.12) !important;
    box-shadow: 0 8px 28px rgba(0,0,0,0.5) !important;
}
[data-baseweb="list-item"]:hover { background: rgba(9,132,227,0.15) !important; }

"""

# ── PO Processing Engine page ─────────────────────────────────────────────────

PO_CSS = (
    CHROME_HIDE
    + BACKGROUND
    + PADDED_LAYOUT
    + IFRAME_ELEMENT_CONTAINER
    + """
iframe { border: none !important; background: #0c1929; }
"""
    + HEADER_TOOLBAR_TEXT
    + MAIN_TEXT
    + MAIN_LINK
    + SIDEBAR_BASE
    + """
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] * { color: #9db9cc !important; opacity: 1 !important; }
"""
    + ALERT_ERROR
    + """
[data-testid="stCode"], [data-testid="stCode"] > div, [data-testid="stCode"] pre {
    background: #091d36 !important; color: #a8cce0 !important;
}
"""
)

# ── EDI Validator page (full-bleed iframe) ────────────────────────────────────

EDI_CSS = (
    BACKGROUND
    + SIDEBAR_BASE
    + """
.block-container { padding-top: 0rem; padding-bottom: 0rem; padding-left: 0rem; padding-right: 0rem; max-width: 100% !important; }
iframe { height: 92vh !important; min-height: 700px; border: none !important; outline: none !important; box-shadow: none !important; }
"""
    + CHROME_HIDE
    + HEADER_TOOLBAR_TEXT
    + """
[data-testid="stElementToolbar"] { display: none !important; }
[data-testid="stElementContainer"]:has(iframe) { outline: none !important; box-shadow: none !important; }
[data-testid="stIFrame"] { outline: none !important; box-shadow: none !important; border: none !important; }
"""
)

# ── Marketplace Email page (full-bleed iframe below Streamlit's fixed header) ──
# Same as the EDI page, except the frame starts under the 3.75rem header and fills the rest
# of the viewport, so the tool's own title bar is not hidden and there is no dead strip below.

MARKETPLACE_CSS = (
    EDI_CSS
    + """
.block-container,
[data-testid="stAppViewBlockContainer"] { padding-top: 3.75rem !important; padding-bottom: 2rem !important; }
iframe { height: auto !important; min-height: 0 !important; }
.st-key-mkt_form iframe { height: calc(100vh - 3.75rem) !important; min-height: 0 !important; }
.st-key-mkt_panel { padding: 1.25rem 2rem 0.5rem 2rem; max-width: 1100px; margin: 0 auto; }
.st-key-mkt_panel, .st-key-mkt_panel p, .st-key-mkt_panel li, .st-key-mkt_panel label,
.st-key-mkt_panel [data-testid="stMarkdownContainer"], .st-key-mkt_panel [data-testid="stCaptionContainer"] {
    color: #c4daea !important;
}
.st-key-mkt_panel h2, .st-key-mkt_panel h3 { color: #e8f4fc !important; margin-top: 0; }
.st-key-mkt_panel [data-testid="stExpander"] { background: #102238; border: 1px solid rgba(255,255,255,0.09); border-radius: 10px; }
.st-key-mkt_panel [data-testid="stExpander"] summary { color: #e8f4fc !important; background: transparent !important; }
.st-key-mkt_panel iframe { height: 420px !important; min-height: 0 !important; border-radius: 8px; background: #ffffff; }
.st-key-golive_form iframe { height: calc(100vh - 3.75rem) !important; min-height: 0 !important; }
.st-key-golive_panel { padding: 1.25rem 2rem 0.5rem 2rem; max-width: 1100px; margin: 0 auto; }
.st-key-golive_panel, .st-key-golive_panel p, .st-key-golive_panel li, .st-key-golive_panel label,
.st-key-golive_panel [data-testid="stMarkdownContainer"], .st-key-golive_panel [data-testid="stCaptionContainer"] {
    color: #c4daea !important;
}
.st-key-golive_panel h2, .st-key-golive_panel h3 { color: #e8f4fc !important; margin-top: 0; }
.st-key-golive_panel [data-testid="stExpander"] { background: #102238; border: 1px solid rgba(255,255,255,0.09); border-radius: 10px; }
.st-key-golive_panel [data-testid="stExpander"] summary { color: #e8f4fc !important; background: transparent !important; }
.st-key-golive_panel iframe { height: 420px !important; min-height: 0 !important; border-radius: 8px; background: #ffffff; }
"""
)

# ── SOQL Builder page ─────────────────────────────────────────────────────────

SOQL_CSS = (
    """
/* ── Global reset ── */
html, body, [class*="css"] {
    font-family: 'Inter', 'Segoe UI', Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
}
"""
    + CHROME_HIDE
    + SCROLLBAR
    + BACKGROUND
    + PADDED_LAYOUT
    + """
[data-testid="stAppViewContainer"],
.main .block-container { min-height: 0 !important; }
"""
    + IFRAME_ELEMENT_CONTAINER
    + """
iframe { border: none !important; }
"""
    + HEADER_TOOLBAR_TEXT
    + MAIN_TEXT
    + MAIN_LINK
    + SIDEBAR_BASE_SHADOW
    + """
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {
    color: #eaf3fb !important;
    letter-spacing: 0.2px;
    font-size: 0.95rem !important;
}
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] small,
section[data-testid="stSidebar"] .stCaption { color: #6a8fa8 !important; font-size: 0.79rem; }
section[data-testid="stSidebar"] .stButton > button {
    background: rgba(255,255,255,0.07);
    color: #d4e8f4 !important;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 8px;
    font-size: 0.83rem;
    font-weight: 500;
    transition: all 0.18s;
}
section[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(255,255,255,0.13);
    border-color: rgba(255,255,255,0.22);
}

/* ── Caption / small text ── */
.stCaption, small,
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] *,
[data-testid="stCaptionContainer"] p {
    color: #9db9cc !important;
    opacity: 1 !important;
    font-size: 0.85rem !important;
}

/* ── Alert boxes ── */
[data-testid="stInfo"] {
    background: rgba(9,132,227,0.09) !important;
    border-radius: 10px; border-left: 3px solid #0984e3; padding: 0.7rem 1rem;
}
[data-testid="stSuccess"] {
    background: rgba(0,184,148,0.09) !important;
    border-radius: 10px; border-left: 3px solid #00b894; padding: 0.7rem 1rem;
}
[data-testid="stWarning"] {
    background: rgba(253,203,110,0.09) !important;
    border-radius: 10px; border-left: 3px solid #fdcb6e; padding: 0.7rem 1rem;
}
"""
    + ALERT_ERROR
    + """
/* ── Code blocks ── */
[data-testid="stCode"],
[data-testid="stCode"] > div {
    background: #091d36 !important;
    border-radius: 10px !important;
    border: 1px solid rgba(255,255,255,0.07) !important;
}
[data-testid="stCode"] pre {
    background: #091d36 !important; color: #a8cce0 !important;
    font-family: 'Fira Code','Cascadia Code',Consolas,monospace !important;
    font-size: 0.82rem !important; line-height: 1.65 !important;
}
code {
    background: rgba(9,132,227,0.12) !important;
    color: #7dd3fc !important;
    border-radius: 4px !important; padding: 2px 6px !important; font-size: 0.83em !important;
}

/* ── Spinner ── */
[data-testid="stSpinner"] { color: #0984e3 !important; }
"""
)

# ── Developer Console page ────────────────────────────────────────────────────
# The main stylesheet plus styling for the main-area buttons it doesn't cover
# (the Order Validation page only has a primary button there). Matches the
# sidebar buttons: translucent fill, light text, 8px radius.

DEVCONSOLE_EXTRA_CSS = """
/* ── Secondary + download buttons in the main area ── */
.main .stDownloadButton > button,
.main .stButton > button[kind="secondary"] {
    background: rgba(255,255,255,0.07);
    color: #d4e8f4 !important;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 8px;
    font-size: 0.83rem;
    font-weight: 500;
    transition: all 0.18s;
}
.main .stDownloadButton > button:hover,
.main .stButton > button[kind="secondary"]:hover {
    background: rgba(255,255,255,0.13);
    border-color: rgba(255,255,255,0.22);
}
.main .stDownloadButton > button p,
.main .stButton > button[kind="secondary"] p { color: #d4e8f4 !important; }
"""

DEVCONSOLE_CSS = MAIN_CSS + DEVCONSOLE_EXTRA_CSS

# ── PO validation pages (/pov, /povAgent, /pov_EDI) ───────────────────────────
# The developer-console style, but using the full page width instead of the main stylesheet's
# 1440px column, which left an empty band on the right of wide screens.

POV_CSS = (
    DEVCONSOLE_CSS
    + """
.main .block-container,
[data-testid="stAppViewBlockContainer"] { max-width: 100% !important; }
"""
)

# ── Home (card landing page) ──────────────────────────────────────────────────

HOME_CSS = (
    CHROME_HIDE
    + BACKGROUND
    + HEADER_TOOLBAR_TEXT
    + MAIN_TEXT
    + SIDEBAR_BASE
    + """
.block-container { max-width: 1280px !important; padding-top: 3rem !important; }
.home-hero { text-align: center; margin: 1rem 0 2.2rem 0; }
.home-hero h1 { font-size: 2.1rem; font-weight: 800; color: #e8f4fc !important; margin: 0 0 0.4rem 0; padding: 0; }
.home-hero p { font-size: 1.05rem; color: #8ab4cc !important; margin: 0; }
.home-group {
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.16em; text-transform: uppercase;
    color: #7f9db3 !important; margin: 1.6rem 0 0.6rem 0.2rem;
}
/* Card style: a flat, quiet tile (soft shadow, no hover effect), an icon in a rounded square on the left, a bold title
   and a lighter description beneath it. Only the shape changes here: every colour below is the one the cards already had. */
[class*="st-key-home_card_"] {
    position: relative;
    background: #102238 !important;
    border: 1px solid rgba(255,255,255,0.09) !important;
    border-radius: 12px !important;
    padding: 0.35rem 0.4rem !important;
    box-shadow: 0 1px 3px rgba(0,0,0,0.28);
}
/* Cards in a row are the same height, as in a tidy grid. Streamlit wraps each card in column > block > wrapper, so each
   level is made a stretching flex child. Scoped to rows that hold a home card, so no other page is affected. */
[data-testid="stHorizontalBlock"]:has([class*="st-key-home_card_"]) { align-items: stretch !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-home_card_"]) > [data-testid="stColumn"] { display: flex !important; flex-direction: column !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-home_card_"]) > [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
    flex: 1 1 auto !important; display: flex !important; flex-direction: column !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-home_card_"]) > [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] {
    flex: 1 1 auto !important; display: flex !important; flex-direction: column !important;
}
[class*="st-key-home_card_"] { flex: 1 1 auto !important; }
.home-card { display: flex; gap: 1.1rem; align-items: flex-start; min-height: 5.6rem; padding: 0.55rem 0.45rem; }
.home-card-icon {
    flex: 0 0 auto; width: 2.8rem; height: 2.8rem; border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    background: rgba(125,211,252,0.10); font-size: 1.35rem;
}
.home-card-title { font-size: 1rem; font-weight: 600; color: #e8f4fc !important; margin-bottom: 0.35rem; line-height: 1.3; }
.home-card-desc { font-size: 0.86rem; line-height: 1.6; color: #9db9cc !important; }
/* The whole card is the click target: a small script in Home.py forwards a click anywhere on
   the card to the real Streamlit page link below, which is kept in the page but not shown. */
[class*="st-key-home_card_"] { cursor: pointer; }
[class*="st-key-home_card_"] [data-testid="stPageLink"] {
    position: absolute; width: 1px; height: 1px; margin: 0; overflow: hidden; opacity: 0;
}
"""
)

# ── Jira Dashboard page ───────────────────────────────────────────────────────
# SOQL_CSS plus a brighter, larger intro caption: the dashboard below it is a white panel, and the
# default caption (small, muted blue on the dark bar) is hard to read next to it.

JIRA_CSS = (
    SOQL_CSS
    + """
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] *,
[data-testid="stCaptionContainer"] p {
    color: #e8f4fc !important;
    font-size: 1rem !important;
    line-height: 1.5 !important;
}
"""
)

# ── EDI 850 Analyzer page ─────────────────────────────────────────────────────
# DEVCONSOLE_CSS plus fixes for widgets it leaves pale-on-white or too dim on the dark background: the upload
# dropzone and its button, the multiselect (box, placeholder and chips), download buttons, captions, and the
# data table. Only this page uses it. Selectors use data-testid names, which Streamlit keeps stable, and
# !important because the base theme sets the same properties.

EDI_ANALYZER_CSS = (
    DEVCONSOLE_CSS
    + """
/* ── Upload dropzone: dark, with readable text and button ── */
[data-testid="stFileUploaderDropzone"] {
    background: #12263e !important;
    border: 1px dashed rgba(255,255,255,0.22) !important;
    border-radius: 10px !important;
}
[data-testid="stFileUploaderDropzone"] *,
[data-testid="stFileUploaderDropzoneInstructions"] * { color: #d4e8f4 !important; }
[data-testid="stFileUploaderDropzone"] small { color: #9db9cc !important; font-size: 0.85rem !important; }
[data-testid="stFileUploaderDropzone"] button {
    background: rgba(255,255,255,0.10) !important;
    border: 1px solid rgba(255,255,255,0.25) !important;
    border-radius: 8px !important;
}
[data-testid="stFileUploaderDropzone"] button:hover { background: rgba(255,255,255,0.18) !important; }
[data-testid="stFileUploaderDropzone"] button * { color: #eaf3fb !important; }
[data-testid="stFileUploader"] label, [data-testid="stFileUploader"] label * { color: #c4daea !important; }
[data-testid="stFileUploaderFile"], [data-testid="stFileUploaderFile"] * { color: #d4e8f4 !important; }

/* ── Multiselect: dark box, readable placeholder, chips and arrow ── */
[data-testid="stMultiSelect"] label, [data-testid="stMultiSelect"] label * { color: #c4daea !important; }
[data-testid="stMultiSelect"] [data-baseweb="select"] > div {
    background: #12263e !important;
    border: 1px solid rgba(255,255,255,0.18) !important;
}
[data-testid="stMultiSelect"] [data-baseweb="select"] * { color: #dceef8 !important; }
[data-testid="stMultiSelect"] input { color: #eaf3fb !important; -webkit-text-fill-color: #eaf3fb !important; }
[data-testid="stMultiSelect"] input::placeholder { color: #9db9cc !important; opacity: 1 !important; }
[data-testid="stMultiSelect"] [class*="placeholder"] { color: #9db9cc !important; opacity: 1 !important; }
[data-testid="stMultiSelect"] [data-baseweb="tag"] { background: rgba(9,132,227,0.30) !important; }
[data-testid="stMultiSelect"] [data-baseweb="tag"] * { color: #eaf3fb !important; }
[data-testid="stMultiSelect"] svg { fill: #9db9cc !important; }
[data-baseweb="popover"] li, [data-baseweb="popover"] [role="option"], [data-baseweb="popover"] [role="option"] * { color: #dceef8 !important; }

/* ── Open dropdown list (Segment, Required?, multiselect): the menu inside the popover is white by default, so the
   pale option text was invisible on it. Give every layer a dark fill and keep the options bright. ── */
[data-baseweb="popover"],
[data-baseweb="popover"] > div,
[data-baseweb="popover"] [data-baseweb="menu"],
[data-baseweb="popover"] [role="listbox"],
[data-baseweb="popover"] ul {
    background: #12263e !important;
}
[data-baseweb="popover"] li,
[data-baseweb="popover"] [role="option"] { background: #12263e !important; }
[data-baseweb="popover"] li *,
[data-baseweb="popover"] [role="option"] *,
[data-baseweb="popover"] [data-baseweb="menu"] * { color: #eaf3fb !important; opacity: 1 !important; }
[data-baseweb="popover"] li:hover,
[data-baseweb="popover"] [role="option"]:hover,
[data-baseweb="popover"] [role="option"][aria-selected="true"],
[data-baseweb="popover"] li[aria-selected="true"] { background: rgba(9,132,227,0.30) !important; }
[data-baseweb="popover"] hr, [data-baseweb="popover"] [role="separator"] { border-color: rgba(255,255,255,0.15) !important; background: rgba(255,255,255,0.15) !important; }

/* ── Single selects (Pick a segment, Required?): same treatment as the multiselect ──
   Measured: the visible box is the first child <div> of [data-baseweb="select"], with a light fill (240,242,246)
   that hides the dark wrapper, and the page's pale text on it (1.1:1). */
[data-testid="stSelectbox"] label, [data-testid="stSelectbox"] label * { color: #c4daea !important; }
[data-testid="stSelectbox"] [data-baseweb="select"] > div {
    background: #12263e !important;
    border: 1px solid rgba(255,255,255,0.18) !important;
}
[data-testid="stSelectbox"] [data-baseweb="select"] * { color: #dceef8 !important; }
[data-testid="stSelectbox"] input { color: #eaf3fb !important; -webkit-text-fill-color: #eaf3fb !important; }
[data-testid="stSelectbox"] svg { fill: #9db9cc !important; }

/* ── Pasted-text box ── */
[data-testid="stTextArea"] textarea { color: #eaf3fb !important; }
[data-testid="stTextArea"] textarea::placeholder { color: #8fb0c6 !important; opacity: 1 !important; }

/* ── Download buttons (any nesting) ── */
[data-testid="stDownloadButton"] button,
.stDownloadButton button {
    background: rgba(255,255,255,0.10) !important;
    border: 1px solid rgba(255,255,255,0.25) !important;
    border-radius: 8px !important;
}
[data-testid="stDownloadButton"] button:hover, .stDownloadButton button:hover { background: rgba(255,255,255,0.18) !important; }
[data-testid="stDownloadButton"] button *, .stDownloadButton button * { color: #eaf3fb !important; font-weight: 600 !important; }

/* ── Captions: brighter and a readable size ── */
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] *,
.stCaption, .stCaption * { color: #b8d4e8 !important; opacity: 1 !important; font-size: 0.92rem !important; line-height: 1.5 !important; }

/* ── Data table text and the tabs, expanders and metrics around it ── */
[data-testid="stDataFrame"] { background: #0e1d32 !important; }
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary * { color: #d4e8f4 !important; }
[data-testid="stMetric"] label, [data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * { color: #9db9cc !important; }
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * { color: #eaf3fb !important; }
[data-testid="stTabs"] button, [data-testid="stTabs"] button * { color: #c4daea !important; }
[data-testid="stTabs"] button[aria-selected="true"], [data-testid="stTabs"] button[aria-selected="true"] * { color: #ffffff !important; }

/* ── Stronger versions of the caption and button-text rules ──
   Measured in the running page: the base theme colours the <p> inside a caption (#4d7a96) and inside a button
   with a more specific selector, so the rules above lost. These repeat them at the <p>, with the app container
   in front to out-rank the base theme. */
[data-testid="stApp"] [data-testid="stCaptionContainer"] p,
[data-testid="stApp"] [data-testid="stCaptionContainer"] span,
[data-testid="stApp"] .stCaption p {
    color: #b8d4e8 !important; opacity: 1 !important; font-size: 0.92rem !important; line-height: 1.5 !important;
}
[data-testid="stApp"] [data-testid="stDownloadButton"] button p,
[data-testid="stApp"] .stDownloadButton button p {
    color: #eaf3fb !important; font-size: 0.9rem !important; font-weight: 600 !important;
}

/* ── Expanders: the title bar turns white when open, so keep it dark like the closed one ──
   Measured: <summary> background rgb(248,249,251) with the page's pale title text on it (1.2:1). */
[data-testid="stExpander"] details,
[data-testid="stExpander"] details[open] { background: rgba(255,255,255,0.03) !important; border-color: rgba(255,255,255,0.10) !important; }
[data-testid="stExpander"] summary,
[data-testid="stExpander"] details[open] > summary,
[data-testid="stExpander"] summary:hover {
    background: #12263e !important;
}
[data-testid="stExpander"] summary:hover { background: #172f4d !important; }
[data-testid="stExpander"] summary svg, [data-testid="stExpander"] summary [data-testid="stIconMaterial"] { color: #d4e8f4 !important; fill: #d4e8f4 !important; }

/* ── Tooltips (the "?" help bubbles and the hover text on buttons) ──
   They are drawn in a layer at the end of <body>, outside the app, with a white box. The paragraph colour meant for
   the dark page reached them and made pale-blue text on white. Dark text on their white box is the right pairing. */
[data-testid="stTooltipContent"],
[data-testid="stTooltipContent"] *,
[data-testid="stTooltipContent"] p,
[data-baseweb="tooltip"] p,
[data-baseweb="tooltip"] [data-testid="stMarkdownContainer"] p {
    color: #1f2937 !important; opacity: 1 !important; font-size: 0.85rem !important; line-height: 1.45 !important;
}
"""
)

_PAGE_CSS = {
    "main": MAIN_CSS,
    "po": PO_CSS,
    "edi": EDI_CSS,
    "marketplace": MARKETPLACE_CSS,
    "golive": MARKETPLACE_CSS,
    "soql": SOQL_CSS,
    "jira": JIRA_CSS,
    "brd": JIRA_CSS,
    "home": HOME_CSS,
    "devconsole": DEVCONSOLE_CSS,
    "povalidation": POV_CSS,
    "povedi": POV_CSS,
    "pov": POV_CSS,
    "edianalyzer": EDI_ANALYZER_CSS,
}


def css_for(page: str) -> str:
    """The stylesheet for a page, as text (no Streamlit call)."""
    try:
        return _PAGE_CSS[page]
    except KeyError:
        raise ValueError(f"Unknown theme page '{page}'. Valid pages: {', '.join(_PAGE_CSS)}.") from None


# Brand header at the top of the sidebar, above the page links. Streamlit builds that
# list itself, so the two lines are CSS pseudo-elements (title before the nav, subtitle
# before its first item) instead of markup. Appended for every page by apply_theme.
SIDEBAR_BRAND = """
[data-testid="stSidebarNav"]::before {
    content: "ProdOps";
    display: block;
    padding: 1.1rem 1.2rem 0 1.2rem;
    font-size: 1.45rem;
    font-weight: 800;
    letter-spacing: 0.01em;
    color: #4fc3d9 !important;
}
/* The automatic page list is not shown: the Home cards and the "← Home" link cover navigation. */
[data-testid="stSidebarNavItems"],
[data-testid="stSidebarNavSeparator"],
[data-testid="stSidebarNav"] button { display: none !important; }
[data-testid="stSidebarNav"]::after {
    content: "PRODOPS TEST AUTOMATION";
    display: block;
    padding: 0.15rem 1.2rem 1rem 1.2rem;
    margin: 0 0 0.6rem 0;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.16em;
    color: #7f9db3 !important;
    border-bottom: 1px solid rgba(255,255,255,0.08);
}
"""


BACK_HOME_CSS = """
/* Floats above the header bar on every page, so it never depends on a page's own top padding
   (some pages have none) and never moves the page layout. Top right, clear of the sidebar toggle. */
.st-key-back_home {
    position: fixed !important; top: 0.6rem !important; left: auto !important; bottom: auto !important;
    right: 6rem !important; z-index: 1000002; margin: 0 !important; padding: 0 !important;
    width: auto !important; height: auto !important; transform: none !important;
}
.st-key-back_home [data-testid="stPageLink"] { margin: 0 !important; padding: 0 !important; }
.st-key-back_home [data-testid="stPageLink"] a {
    display: inline-flex; height: 2rem; line-height: 1; align-items: center;
    padding: 0 0.8rem !important; border-radius: 8px; white-space: nowrap;
    border: 1px solid rgba(125,211,252,0.35); background: rgba(125,211,252,0.08) !important;
}
.st-key-back_home [data-testid="stPageLink"] a,
.st-key-back_home [data-testid="stPageLink"] a * { color: #7dd3fc !important; font-weight: 600; font-size: 0.9rem; }
.st-key-back_home [data-testid="stPageLink"] a:hover { background: rgba(125,211,252,0.18) !important; }
"""


# ── Recent tools (sidebar) ────────────────────────────────────────────────────
# The tools the user has opened, newest first, with the date. Kept in data/recent_tools.json
# (local, git-ignored). apply_theme records a visit on every tool page and shows the list.

RECENT_FILE = Path(__file__).resolve().parent / "data" / "recent_tools.json"
RECENT_MAX = 8
RECENT_MIN_GAP_SECONDS = 60  # don't rewrite the file on every Streamlit rerun

# page key -> (icon, title, page file); same tools as the cards on Home.py
RECENT_TOOLS = {
    "main": ("📋", "Order Validation", "pages/Order_Validation.py"),
    "po": ("📄", "PO Processing Engine", "pages/PO_Processing_Engine.py"),
    "soql": ("🔍", "SOQL Builder", "pages/SOQL_Builder.py"),
    "jira": ("📊", "Jira Dashboard", "pages/Jira_Dashboard.py"),
    "edi": ("🧾", "EDI Order Ops Tool", "pages/EDI_Validator.py"),
    "marketplace": ("✉️", "Marketplace Email", "pages/Marketplace_Email.py"),
    "golive": ("🎉", "Go-Live Congrats", "pages/Go_Live_Congrats.py"),
    "devconsole": ("💻", "Developer Console", "pages/Developer_Console.py"),
    "povalidation": ("📑", "PO Validation (+ JSON)", "pages/PO_Validation.py"),
    "povedi": ("📨", "PO Validation (+ EDI 850)", "pages/PO_Validation_EDI.py"),
    "pov": ("🗂️", "PO Validation (PO only)", "pages/PO_Validation_POV.py"),
    "brd": ("📝", "BRD-Jira Validator", "pages/BRD_Jira_Validator.py"),
    "edianalyzer": ("🔬", "EDI 850 Analyzer", "pages/EDI_Analyzer.py"),
}

SIDEBAR_RECENT = """
.st-key-recent_tools { padding: 0.2rem 0.4rem 0 0.4rem; }
.recent-label {
    font-size: 0.68rem; font-weight: 700; letter-spacing: 0.16em; text-transform: uppercase;
    color: #7f9db3 !important; margin: 0.4rem 0 0.4rem 0.8rem;
}
.st-key-recent_tools [data-testid="stPageLink"] { margin: 0; }
.st-key-recent_tools [data-testid="stPageLink"] a { padding: 0.3rem 0.8rem 0 0.8rem; border-radius: 8px 8px 0 0; min-height: 0; }
.st-key-recent_tools [data-testid="stPageLink"] a:hover { background: rgba(125,211,252,0.10) !important; }
.recent-date {
    font-size: 0.78rem; color: #7f9db3 !important; margin: -0.55rem 0 0.35rem 2.75rem; line-height: 1.2;
}
"""


def _load_recent() -> list:
    try:
        data = json.loads(RECENT_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [e for e in data if isinstance(e, dict) and e.get("key") in RECENT_TOOLS and e.get("opened")]


def _record_visit(page: str, now: datetime = None) -> None:
    """Move the page to the top of the recent list (skipped if it was just recorded)."""
    if page not in RECENT_TOOLS:
        return
    now = now or datetime.now()
    try:
        RECENT_FILE.parent.mkdir(exist_ok=True)
        # Every browser tab is its own session and several can record a visit at once. The read, the change and
        # the write happen under one lock, and the file is replaced atomically, so no visit is lost and a reader
        # never sees a half-written file.
        with file_lock("recent_tools", timeout=5):
            entries = _load_recent()
            if entries and entries[0]["key"] == page:
                try:
                    if (now - datetime.fromisoformat(entries[0]["opened"])).total_seconds() < RECENT_MIN_GAP_SECONDS:
                        return
                except ValueError:
                    pass
            entries = [e for e in entries if e["key"] != page]
            entries.insert(0, {"key": page, "opened": now.isoformat(timespec="seconds")})
            tmp = RECENT_FILE.with_name(f"{RECENT_FILE.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(entries[:RECENT_MAX], indent=2), encoding="utf-8")
            os.replace(tmp, RECENT_FILE)
    except (OSError, LockTimeout):
        pass


def _date_label(opened: str, now: datetime = None) -> str:
    """Return "Today", "Yesterday", otherwise dd/mm/yyyy."""
    now = now or datetime.now()
    try:
        day = datetime.fromisoformat(opened).date()
    except ValueError:
        return ""
    if day == now.date():
        return "Today"
    if day == (now - timedelta(days=1)).date():
        return "Yesterday"
    return day.strftime("%d/%m/%Y")


def _render_recent() -> None:
    entries = _load_recent()
    if not entries:
        return
    with st.sidebar:
        with st.container(key="recent_tools"):
            st.markdown('<div class="recent-label">Recent</div>', unsafe_allow_html=True)
            for entry in entries[:RECENT_MAX]:
                icon, title, page_file = RECENT_TOOLS[entry["key"]]
                st.page_link(page_file, label=title, icon=icon)
                st.markdown(f'<div class="recent-date">{_date_label(entry["opened"])}</div>', unsafe_allow_html=True)


# Opens the sidebar "Recent" links and the "← Home" link in a new tab, like the cards on Home, so a click never replaces
# the tool the user is working in. Streamlit turns a click on its page links into in-tab navigation, so the click is
# caught first (capture phase) and window.open is used instead. "← Home" uses a fixed window name, so clicking it
# again brings the same Home tab forward instead of opening another. If a popup blocker refuses the open, the link
# falls back to navigating the current tab, so a click never does nothing. The listener is kept on the main page
# (window.parent) and replaced on each run, so they do not pile up.
NEW_TAB_LINKS_JS = """
<script>
  (function () {
    var host;
    try { host = window.parent; host.document; } catch (e) { return; }
    if (host.__ovSidebarHook) { host.document.removeEventListener("click", host.__ovSidebarHook, true); }
    var hook = function (event) {
      if (event.defaultPrevented || event.button !== 0) { return; }
      var target = event.target;
      if (!target || !target.closest) { return; }
      var link = target.closest('.st-key-recent_tools [data-testid="stPageLink"] a, .st-key-back_home [data-testid="stPageLink"] a');
      if (!link) { return; }
      event.preventDefault();
      event.stopPropagation();
      var isHome = !!link.closest(".st-key-back_home");
      var href = link.getAttribute("href");
      if (isHome && !href) {
        // Streamlit renders the link to the entry page (Home.py) with an empty href, which would resolve to the page
        // we are on. Its own sidebar navigation carries Home's real URL, so take it from there.
        var nav = [].slice.call(host.document.querySelectorAll('[data-testid="stSidebarNav"] a'))
          .filter(function (a) { return /^home$/i.test((a.textContent || "").trim()); })[0];
        href = nav ? nav.getAttribute("href") : new URL("./", host.location.href).pathname.replace(/[^/]*$/, "");
      }
      var url = new URL(href, host.location.href).href;
      // Home has one window, and so does every tool page: opening a page again goes to the tab it already has.
      var opened = host.open(url, isHome ? "ovHome" : "ovPage_" + new URL(url).pathname.replace(/[^A-Za-z0-9_]/g, "_"));
      // Blocked: go there in this tab instead. This script runs in a sandboxed component iframe that is not allowed to
      // navigate the page above it (location.assign throws a SecurityError), so an anchor is created in the top
      // document and clicked: that is a navigation by the page itself, which the sandbox does not restrict.
      if (!opened) {
        var go = host.document.createElement("a");
        go.href = url; go.target = "_self"; go.rel = "noopener"; go.style.display = "none";
        host.document.body.appendChild(go); go.click(); go.remove();
      }
      else { try { opened.focus(); } catch (e) { /* the browser decides */ } }
    };
    host.__ovSidebarHook = hook;
    host.document.addEventListener("click", hook, true);
  })();
</script>
"""


def apply_theme(page: str) -> None:
    """Inject a page's stylesheet. Call after st.set_page_config().

    Every page except Home also gets a "← Home" link at the top of the main area and is
    recorded in the sidebar's Recent list, which every page shows.
    """
    st.markdown(
        "<style>" + css_for(page) + SIDEBAR_BRAND + BACK_HOME_CSS + SIDEBAR_RECENT + "</style>",
        unsafe_allow_html=True,
    )
    if page != "home":
        with st.container(key="back_home"):
            st.page_link("Home.py", label="← Home")
        _record_visit(page)
    _render_recent()
    components.html(NEW_TAB_LINKS_JS, height=0)
    if tab_guard.is_guarded(page):
        # One open tab per tool page: a second tab on the same page is covered by a notice until the first is closed.
        components.html(tab_guard.script(page, RECENT_TOOLS[page][1]), height=0)
    elif page == "home":
        components.html(tab_guard.HOME_SCRIPT, height=0)     # Home owns its window name; see tab_guard.HOME_SCRIPT
