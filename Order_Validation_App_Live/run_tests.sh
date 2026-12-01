#!/bin/bash
# Runs every test script in this folder with the interpreter the app itself uses, and ends with one verdict.
#
# The tests are plain-assert scripts, not pytest tests: run them with the same Python that launch.sh uses
# (the one that has streamlit and pandas that agree with each other). Running them under pytest in a different
# Python can fail on that Python's own broken packages, not on this code.
#
#   ./run_tests.sh              the quick suites (about a minute)
#   ./run_tests.sh --browser    also the two real-Chrome suites (test_home_newtab.py, test_tab_guard_browser.py), macOS only.
#                               They start the app on spare ports and open pages in it, so those visits are added to the
#                               real Recent list in data/recent_tools.json. To avoid that, run them from a scratch copy.
#   APP_PYTHON=/path/to/python3 ./run_tests.sh      use another interpreter

cd "$(dirname "$0")" || exit 1

PY="${APP_PYTHON:-}"
if [ -z "$PY" ]; then
    # launch.sh runs `streamlit` from PATH, so use the interpreter that streamlit's script belongs to.
    STREAMLIT_BIN="$(command -v streamlit)"
    if [ -n "$STREAMLIT_BIN" ]; then
        PY="$(head -1 "$STREAMLIT_BIN" | sed 's/^#!//')"
    fi
fi
[ -x "$PY" ] || PY="$(command -v python3)"

echo "Using $PY"
"$PY" -c "import streamlit, pandas" 2>/dev/null || {
    echo "This interpreter cannot import streamlit and pandas together, so the tests cannot run here."
    echo "Set APP_PYTHON to the Python that launch.sh uses."
    exit 2
}

SUITES="test_edi_analyzer.py test_edi_template.py test_golive_flow.py test_server_guard.py test_pov_edi.py test_recent_tools.py test_status_ui.py test_render.py test_tab_guard.py"
[ "$1" = "--browser" ] && SUITES="$SUITES test_home_newtab.py test_tab_guard_browser.py"

failed=0
for t in $SUITES; do
    # A listed suite that is missing is a failure, not something to skip: a renamed or deleted test must not pass silently.
    if [ ! -f "$t" ]; then
        echo "FAIL  $t (file not found)"
        failed=1
        continue
    fi
    if "$PY" "$t" > /tmp/ov_test_out.txt 2>&1; then
        echo "PASS  $t"
    else
        echo "FAIL  $t"
        tail -15 /tmp/ov_test_out.txt | sed 's/^/        /'
        failed=1
    fi
done

# The gateway's "Starting…" page and the one-tab-per-page guard are JavaScript, so they run with node.
if command -v node > /dev/null 2>&1; then
    for t in test_gateway_page.js test_tab_guard_sim.js; do
        if [ ! -f "$t" ]; then
            echo "FAIL  $t (file not found)"
            failed=1
        elif node "$t" > /tmp/ov_test_out.txt 2>&1; then
            echo "PASS  $t"
        else
            echo "FAIL  $t"
            tail -15 /tmp/ov_test_out.txt | sed 's/^/        /'
            failed=1
        fi
    done
else
    echo "SKIP  test_gateway_page.js and test_tab_guard_sim.js (node is not installed)"
fi

if [ "$failed" = "0" ]; then echo "ALL SUITES PASSED"; else echo "SOME SUITES FAILED"; fi
exit $failed
