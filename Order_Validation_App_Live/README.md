# Order Validation App

Streamlit app that validates Salesforce orders against a set of business rules, authenticated via Salesforce CLI (no username/password required). It also hosts a few related tools as extra pages (see [Pages](#pages)).

Supports both **QA** and **UAT** Salesforce sandboxes.

---

## Launch (Single Command)

```bash
./launch.sh
```

The script handles everything automatically:
1. Installs any missing dependencies (`requirements.txt`, which also covers the PO Processing Engine)
2. Starts the Salesforce bridge server for the EDI tool (port 3001) if it isn't already running
3. Launches the app at `http://localhost:8501`
4. Select **QA** or **UAT** from the Environment dropdown in the app sidebar

The first time, make the launcher executable: `chmod +x launch.sh`.

---

## Pages

| Page | File | What it does | Needs |
|---|---|---|---|
| **Home** (entry) | `Home.py` | Card landing page; each card opens one of the pages below **in its own browser tab**, so several tools can be used side by side and Home stays open | none |
| **Order Validation** | `pages/Order_Validation.py` | Validates one or more orders against the business rules, with booking line item checks | `sf` CLI |
| **EDI Order Ops Tool** | `pages/EDI_Validator.py` | Embeds `assets/EDI_Order_Ops_Tool.html`, which queries order/quote data through the local bridge server (`bridge/sf-bridge-server.js`) | `sf` CLI, Node.js |
| **Developer Console** | `pages/Developer_Console.py` | Runs Anonymous Apex and SOQL against QA/UAT through `sf`. Statements that look like DML ask for confirmation first. Keeps a run history | `sf` CLI |
| **PO Validation (+ JSON)** | `pages/PO_Validation.py` | Saves an uploaded PO (and optional JSON order file), then **Open in Claude Code** opens Terminal with Claude Code already running `/povAgent` on those files. You only approve its prompts there (your company's tool-validation policy requires a person to); the page then picks up the finished Excel report and Google Sheet link from `claude_outputs/povAgent_outputs` by itself. A copy-paste command is kept as a fallback. Salesforce QA/UAT only | Claude Code, `sf` CLI (aliases `rbkqa` / `rbkuat`), `~/venv` with `pypdf pdfplumber openpyxl` |
| **PO Validation (+ EDI 850)** | `pages/PO_Validation_EDI.py` | The same flow as PO Validation (+ JSON), but runs the `/pov_EDI` skill with an optional **X12 850 `.edi` file** (any file name ending in `.edi`) in place of the JSON file. Upload it here: the Claude Code editor refuses to attach `.edi` files. Outputs go to `claude_outputs/pov_EDI_outputs`. Shares `pov_page.py` | Claude Code, `sf` CLI (aliases `rbkqa` / `rbkuat`), `~/venv` with `pypdf pdfplumber openpyxl` |
| **PO Validation (PO only)** | `pages/PO_Validation_POV.py` | The same flow as PO Validation (+ JSON), but runs the `/pov` skill: PO only, no JSON order file. Outputs go to `claude_outputs/pov_outputs`. Both pages share `pov_page.py` | Claude Code, `sf` CLI (aliases `rbkqa` / `rbkuat`), `~/venv` with `pypdf pdfplumber openpyxl` |
| **Marketplace Email** | `pages/Marketplace_Email.py` | Fill in the form, then **Send Email** renders the real email, shows To / CC / Subject and a preview, and on confirm opens Terminal with Claude Code already running `/MarketPlaceAutomation`: you only approve the Gmail send there (your company's tool-validation policy requires a person to). **Create draft** puts the email in your Gmail drafts in the background with no prompt; you press Send in Gmail. If the page can't be reached, the form falls back to the old copy-the-command dialog. Logic is in `marketplace_flow.py` | Claude Code, Gmail set up in your Claude config, `~/venv` |
| **BRD-Jira Validator** | `pages/BRD_Jira_Validator.py` | Embeds the BRD-Jira Validator (`brd-jira-ui/`, its own FastAPI server on port 8030, started on first visit). Compares a BRD (Google Doc link or uploaded Word file) with the Jira tickets it links to and highlights mismatches | `brd-jira-ui/.env` or `jira-dashboard/.env` for Jira, `ANTHROPIC_API_KEY` in `brd-jira-ui/.env` for the Claude analysis |
| **Go-Live Congrats** | `pages/Go_Live_Congrats.py` | The go-live message form (`assets/Go_Live_Congrats_UI.html`, a copy of the `/go-live-congrats` skill's form). **Send via Claude** shows the channels and the exact message under the form; on **Confirm and post** it opens Terminal with Claude Code already running `/go-live-congrats`, and you only approve the Slack post there (your company's tool-validation policy requires a person to). The page then shows "Posted" by itself. If the page can't be reached, the form falls back to copying the command. The form's own Send to Slack (bot token) and image-analysis (Anthropic key) features are unchanged and bypass this confirm step. Logic is in `golive_flow.py` | Claude Code, Slack MCP server |
| **SOQL Builder** | `pages/SOQL_Builder.py` | Visual SOQL builder (`soql-builder/`), a local Node server started on demand | Node.js |
| **PO Processing Engine** | `pages/PO_Processing_Engine.py` | Edit a distributor's purchase order and regenerate the PDF, optionally pre-filled from a Salesforce Quote. See [`po-processing-engine/README.md`](po-processing-engine/README.md) | `sf` CLI, Python deps |

Each page lives in `pages/` and starts its own local server (where it needs one) the first time it is opened. Those servers keep running after Streamlit stops.

**Home shows the tools as one grid of cards, three per row, with no section headings.** The order follows the `GROUPS`
list in `Home.py` (Validate an order · Validate a purchase order · Read and prepare documents · Salesforce and Jira ·
Communicate · Troubleshoot), which is kept for the ordering only. The three PO validators are named by what they take:
**(PO only)**, **(+ JSON)** and **(+ EDI 850)**. A card can be left off Home without deleting its page by adding its title
to `HIDDEN_CARDS` in `Home.py` (the EDI 850 Analyzer is hidden this way; it opens from the **EDI Analyzer** button on the
EDI Order Ops Tool). Page file names and URLs did not change.

**One status pattern.** Order Validation and the EDI 850 Analyzer show results the same way (`status_ui.py`): ✅ green
pass, ❌ red fail, ⚠️ amber warning, ℹ️ blue N/A or info, coloured table rows, and the same Total / Passed / Failed strip.
This matches the colours the PO validators use in their Excel reports.

---

## Using several tools at once

Every card on Home, every link under **Recent** in the sidebar, and **← Home** open in a **new browser tab**
(**← Home** brings the existing Home tab forward instead of opening another). So you can, for example, keep
EDI 850 Analyzer and EDI Validator open side by side.

- **Each tab is its own session.** Only **Order Validation** and **Developer Console** keep anything in the
  session: the QA / UAT choice and the Salesforce **Connect** click. A new tab asks for those again, and Order
  Validation's last-run results are not carried over to another tab. The other tools keep nothing.
- **Nothing is closed for you.** Returning to Home no longer closes tool tabs; close them yourself. Stopping the app
  with Ctrl+C in the `launch.sh` terminal still closes the app's tabs.
- **Popup blockers.** If a browser blocks the new tab, the click opens the page in the current tab instead.
- Tools with their own server (PO Processing Engine, Jira Dashboard, BRD-Jira Validator, SOQL Builder) can be open in
  several tabs at once; only one tab starts the server (`server_guard.py`).

## Ports

| Port | What | Started by |
|---|---|---|
| 8501 | The app (or the gateway in front of it, see below) | `./launch.sh` (override with `STREAMLIT_PORT`) |
| 8510 | Internal Streamlit instance behind the gateway | `gateway.js` |
| 3001 | Salesforce bridge for the EDI tool (hard-coded in `bridge/sf-bridge-server.js` and the EDI HTML) | `launch.sh` / `gateway.js` |
| 8012 | PO Processing Engine when embedded (override with `PO_ENGINE_PORT`) | `pages/PO_Processing_Engine.py` |
| 8010 | PO Processing Engine when run on its own (`uvicorn main:app`) | you |
| 4580 | SOQL Builder when embedded (override with `SOQL_BUILDER_PORT`) | `pages/SOQL_Builder.py` |
| 8030 | BRD-Jira Validator when embedded (override with `BRD_JIRA_PORT`) | `pages/BRD_Jira_Validator.py` |

Server logs: `/tmp/sf_bridge_server.log`, `/tmp/po_processing_engine_server.log`, `/tmp/soql_builder_server.log`, `/tmp/brd_jira_validator_server.log`.

---

## Environments

| Environment | Alias | Login URL |
|---|---|---|
| QA  | `qa-org`  | `https://rubrikinc--rbkqa.sandbox.my.salesforce.com` |
| UAT | `uat-org` | `https://rubrikinc--rbkuat.sandbox.my.salesforce.com` |

Log in with the device flow:

```bash
sf org login device --alias qa-org  --instance-url https://rubrikinc--rbkqa.sandbox.my.salesforce.com
sf org login device --alias uat-org --instance-url https://rubrikinc--rbkuat.sandbox.my.salesforce.com
```

If `sf org login web` fails with `AuthCodeExchangeError / invalid_grant`, use the device flow above instead.

**Alias note:** the main app uses `qa-org`. The Developer Console tries `qa-org` and then `rbkqa`. The PO Processing Engine uses `rbkqa` (QA) and `uat-org` (UAT). If your QA org is saved under only one of those aliases, the other tools will not find it. Check with `sf org list`.

---

## Using the Order Validation App

1. Select **Environment** (QA or UAT) in the sidebar
2. Click **Connect**
3. Paste one or more **Order Numbers**, or upload a CSV
4. Check the **Target Date** (fetched automatically from the order configuration where available)
5. Adjust **Validation Scope**, upload a **Scenario Matrix** or skip specific checks in the sidebar if needed
6. Click **Run Validation**

Results are shown per order:
- **Order Details**: informational fields and metrics
- **Passed / Failed**: the validation results
- **OrderItem validations**: line item level checks
- **Booking Header and Line Items** comparison against formula-calculated values
- Downloads (CSV / Excel / HTML) and a batch summary when several orders are run

Run history is kept in `data/history.json`. An uploaded scenario matrix is saved to `data/fulfillment_matrix.json`.

---

## Requirements

- Python 3.8+
- [Salesforce CLI](https://developer.salesforce.com/tools/salesforcecli) (`sf`), logged in to the org(s) you use
- [Node.js](https://nodejs.org/), for the EDI Validator (bridge server) and the SOQL Builder
- Access to the Salesforce QA or UAT org

---

## Repository layout

```
Home.py                   Entry script: card landing page linking to every page
pages/Order_Validation.py Order Validation page: sidebar, inputs and the validation/results UI
ov/                       Helpers moved out of the main app, none of which call Streamlit:
                            sf_client (sf CLI queries), calc (dates, expected metrics),
                            booking_compare (booking header / line item checks),
                            storage (run history, scenario matrix), parsing, report (HTML export)
theme.py                  Shared dark-theme CSS; each page calls apply_theme("<page>") after set_page_config
streamlit_app.py          Older copy of the main app. NOT launched by launch.sh; kept for reference
pages/                    Extra Streamlit pages (one file = one sidebar entry)
po-processing-engine/     FastAPI app for the PO Processing Engine (own README)
soql-builder/             Node app for the SOQL Builder page
bridge/                   Node bridge between the EDI tool and the sf CLI
assets/                   EDI_Order_Ops_Tool.html
gateway.js                Optional always-on gateway (see below)
launch.sh                 One-command launcher
data/                     Run history and scenario matrix (local data)
```

---

## Auto-start / auto-stop gateway (local machine only)

Instead of running `./launch.sh` by hand, you can install a small always-on
gateway (`gateway.js`) that sits on `http://localhost:8501` permanently:

- **Visit the URL** → if the app isn't running, the gateway starts it
  automatically (Streamlit on port 8510 + the bridge server) and proxies you
  through once it's ready. This takes a few seconds the first time.
- **Close the browser tab** → after **15 minutes** with no open connection to
  the app, the gateway stops Streamlit and the bridge server to free up
  resources. The gateway itself keeps listening, so visiting the URL again
  later transparently restarts everything.
- A tab left open keeps the app's WebSocket connection alive, so it will not
  be shut down while you're actively using it. Every tool has its own tab,
  so the app stays up until **all** of them are closed.
- The PO Processing Engine and SOQL Builder servers are **not** stopped by the
  gateway (they were started by their pages, not by the gateway).

Environment overrides: `GATEWAY_PORT`, `GATEWAY_BACKEND_PORT`, `GATEWAY_BRIDGE_PORT`, `GATEWAY_IDLE_MS`.

**Install (one-time):**
```bash
bash install_autostart.sh                      # gateway on http://localhost:8501
GATEWAY_PORT=8502 bash install_autostart.sh    # or on http://localhost:8502
```
To change the port later, run the installer again with the new `GATEWAY_PORT`.
This registers the gateway as a per-user `launchd` agent so it also starts
automatically at login. The agent points at the folder you run the script from,
so re-run it if you move or copy this folder.

**Temporarily stop / start it:**
```bash
launchctl bootout   gui/$(id -u)/com.rubrik.order-validation-gateway
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.rubrik.order-validation-gateway.plist
```

**Uninstall:**
```bash
bash uninstall_autostart.sh
```

**Logs:**
- `logs/gateway.log`: gateway start/stop/proxy events
- `logs/app.log`: Streamlit + bridge output from the internal instance
- `logs/launchd.log`: launchd-level stdout/stderr for the gateway process

The standard `./launch.sh` workflow above works exactly as before if you'd
rather run things manually.
