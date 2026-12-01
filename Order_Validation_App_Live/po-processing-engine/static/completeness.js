// Validate Completeness page: sends each chosen JSON file to /api/validate-completeness and shows the reports.
// Every value from a file is put on the page with textContent, never as HTML.

const SEVERITY_LABELS = { error: "Error", warning: "Warning", info: "Info" };

let reports = [];      // [{name, report | null, error}]
let selected = -1;
let activeFilter = "all";
let fieldFilter = "counted";

const FIELD_STATUS_LABELS = { filled: "Filled", missing: "Missing", not_counted: "Not counted" };
// badge colour for a field status: filled is a match, missing is a mismatch, not counted is neutral
const FIELD_STATUS_KIND = { filled: "match", missing: "mismatch", not_counted: "info" };

function showMessage(text, isError) {
    const node = document.getElementById("cpl-message");
    node.textContent = text || "";
    node.hidden = !text;
    node.classList.toggle("message-error", Boolean(isError));
}

function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function badge(kind, text) {
    return el("span", `compare-badge ${kind}`, text);
}

function cell(content, className) {
    const td = el("td", className);
    if (content instanceof Node) td.appendChild(content);
    else td.textContent = content;
    return td;
}

function renderStats(boxId, stats) {
    const box = document.getElementById(boxId);
    box.innerHTML = "";
    for (const [label, value, tone] of stats) {
        const tile = el("div", `compare-stat ${tone || ""}`.trim());
        tile.appendChild(el("strong", "", String(value)));
        tile.appendChild(el("span", "", label));
        box.appendChild(tile);
    }
}

async function validateFile(file) {
    const form = new FormData();
    form.append("json_file", file);
    try {
        const res = await fetch("/api/validate-completeness", { method: "POST", body: form });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) return { name: file.name, report: null, error: body.detail || `Request failed (${res.status})` };
        return { name: file.name, report: body, error: "" };
    } catch (err) {
        return { name: file.name, report: null, error: "Could not reach the server." };
    }
}

let runId = 0;  // bumped by every run and every clear, so a run that was cleared meanwhile does not paint its results

async function run() {
    const files = Array.from(document.getElementById("cpl-files").files);
    if (!files.length) {
        showMessage("Choose at least one JSON file.", true);
        return;
    }
    const button = document.getElementById("cpl-run");
    const clearButton = document.getElementById("cpl-clear");
    const thisRun = ++runId;
    button.disabled = true;
    clearButton.disabled = true;
    showMessage(`Validating ${files.length} file${files.length === 1 ? "" : "s"}…`, false);
    const results = [];
    for (const file of files) results.push(await validateFile(file));
    button.disabled = false;
    clearButton.disabled = false;
    if (thisRun !== runId) return;  // cleared (or restarted) while the files were being checked
    reports = results;
    showMessage("", false);
    renderFiles();
    // A single file opens straight away; with several, the first one that failed does.
    const firstFailed = reports.findIndex((r) => !r.report || !r.report.ok);
    select(files.length === 1 ? 0 : firstFailed >= 0 ? firstFailed : 0);
}

// Puts the page back as it was on load, so another set of files can be validated without reloading it.
function clearAll() {
    runId++;
    reports = [];
    selected = -1;
    activeFilter = "all";
    fieldFilter = "counted";
    document.getElementById("cpl-files").value = "";
    showMessage("", false);
    document.getElementById("cpl-results").hidden = true;
    document.getElementById("cpl-detail").hidden = true;
    // every table and tile row a run filled in, so nothing from the last file is left behind
    for (const id of ["cpl-files-body", "cpl-run-body", "cpl-header-body", "cpl-checklist-body", "cpl-lines-body",
                      "cpl-review-body", "cpl-pages-body", "cpl-findings-body", "cpl-block-body",
                      "cpl-summary", "cpl-detail-summary", "cpl-run-summary", "cpl-fields-summary",
                      "cpl-header-summary", "cpl-checklist-summary", "cpl-lines-summary", "cpl-pages-summary"]) {
        document.getElementById(id).innerHTML = "";
    }
    for (const id of ["cpl-file-count", "cpl-detail-name", "cpl-run-count", "cpl-fields-count", "cpl-header-count",
                      "cpl-checklist-count", "cpl-lines-count", "cpl-review-count", "cpl-pages-count"]) {
        document.getElementById(id).textContent = "";
    }
    // the filter buttons go back to their defaults (Expected, and All)
    document.querySelectorAll("#cpl-field-filters button").forEach((b) => b.classList.toggle("active", b.dataset.filter === "counted"));
    document.querySelectorAll("#cpl-filters button").forEach((b) => b.classList.toggle("active", b.dataset.filter === "all"));
    document.getElementById("cpl-files").focus();
}

function renderFiles() {
    document.getElementById("cpl-results").hidden = false;
    document.getElementById("cpl-file-count").textContent = `(${reports.length} file${reports.length === 1 ? "" : "s"})`;
    const passed = reports.filter((r) => r.report && r.report.ok).length;
    const warnings = reports.reduce((n, r) => n + (r.report ? r.report.summary.warnings : 0), 0);
    renderStats("cpl-summary", [
        ["Files", reports.length],
        ["Passed", passed, passed === reports.length ? "good" : ""],
        ["Failed", reports.length - passed, reports.length - passed ? "bad" : "good"],
        ["Warnings", warnings, warnings ? "warn" : "good"],
    ]);
    const body = document.getElementById("cpl-files-body");
    body.innerHTML = "";
    reports.forEach((entry, index) => {
        const tr = el("tr", "cpl-file-row");
        tr.addEventListener("click", () => select(index));
        tr.appendChild(cell(String(index + 1), "cpl-sno"));
        tr.appendChild(cell(entry.name));
        if (!entry.report) {
            tr.appendChild(cell("—"));
            tr.appendChild(cell(badge("fail", "Not validated")));
            const note = cell(entry.error);
            note.colSpan = 4;
            tr.appendChild(note);
        } else {
            const { report } = entry;
            tr.appendChild(cell(report.distributor || "—"));
            tr.appendChild(cell(badge(report.ok ? "ok" : "fail", report.ok ? "Passed" : "Failed")));
            tr.appendChild(cell(String(report.summary.errors)));
            tr.appendChild(cell(String(report.summary.warnings)));
            tr.appendChild(cell(String(report.summary.expected ?? "—")));
            tr.appendChild(cell(String(report.summary.actual ?? "—")));
        }
        body.appendChild(tr);
    });
}

function select(index) {
    selected = index;
    document.querySelectorAll(".cpl-file-row").forEach((row, i) => row.classList.toggle("selected", i === index));
    const entry = reports[index];
    const detail = document.getElementById("cpl-detail");
    if (!entry || !entry.report) {
        detail.hidden = true;
        return;
    }
    detail.hidden = false;
    document.getElementById("cpl-detail-name").textContent = `(${entry.name})`;
    const { summary } = entry.report;
    renderStats("cpl-detail-summary", [
        ["Checks run", summary.checks],
        ["Errors", summary.errors, summary.errors ? "bad" : "good"],
        ["Warnings", summary.warnings, summary.warnings ? "warn" : "good"],
        ["Info", summary.info],
        ["Fields expected", summary.fields_expected ?? "—"],
        ["Fields filled", summary.fields_actual ?? "—"],
        ["Stage PO expected", summary.expected ?? "—"],
        ["Stage PO actual", summary.actual ?? "—"],
    ]);
    // In page order: run details, header fields, line items (both from renderFields), review items, pages, findings, block.
    renderRun(entry.report);
    renderFields();
    renderChecklist(entry.report);
    renderReview(entry.report);
    renderPages(entry.report);
    renderFindings();
    renderBlock(entry.report);
}

function present(value) {
    return value === null || value === undefined || value === "" ? "—" : String(value);
}

function fullRow(body, text, columns) {
    const tr = el("tr");
    const td = cell(text, "compare-empty");
    td.colSpan = columns;
    tr.appendChild(td);
    body.appendChild(tr);
}

// The run behind the result: ids, versions, counts, checksum, LLM usage, retries and SKU fixes.
function renderRun(report) {
    const run = report.run || {};
    const llm = run.llm || {}, checksum = run.checksum || {};
    const fixes = run.sku_fixes || [];
    renderStats("cpl-run-summary", [
        ["Pages", present(run.page_count)],
        ["Lines", present(run.line_item_count)],
        ["Checksum", checksum.ok === true ? "OK" : checksum.ok === false ? "Failed" : "—", checksum.ok === false ? "bad" : "good"],
        ["LLM calls", present(llm.calls)],
        ["LLM failures", present(llm.failures), llm.failures ? "bad" : "good"],
        ["Retried pages", (run.retried_pages || []).length, (run.retried_pages || []).length ? "warn" : "good"],
        ["SKU fixes", fixes.length, fixes.length ? "warn" : "good"],
    ]);
    // The first card on the page names the file and distributor the sections below are about.
    const entry = reports[selected];
    document.getElementById("cpl-run-count").textContent = `(${entry ? entry.name + " · " : ""}${present(run.distributor)})`;
    const rows = [
        ["Status", run.status],
        ["Distributor", run.distributor],
        ["Distributor version", run.distributor_version],
        ["Prompt version", run.prompt_version],
        ["Correlation id", run.correlation_id],
        ["Trace id", run.trace_id],
        ["Pages (page_count)", run.page_count],
        ["Lines (line_item_count)", run.line_item_count],
        ["Lines in the purchase order", run.lines_in_order],
        ["Checksum", checksum.ok === undefined ? "—"
            : `${checksum.ok ? "OK" : "FAILED"}: line total ${present(checksum.line_sum)} vs ${present(checksum.expected)} (${present(checksum.basis)})`],
        ["LLM model", llm.model],
        ["LLM calls / failures", `${present(llm.calls)} / ${present(llm.failures)}`],
        ["Input tokens", llm.input_tokens],
        ["Output tokens", llm.output_tokens],
        ["Latency (s)", llm.latency_s],
        ["Retried pages", (run.retried_pages || []).length ? run.retried_pages.join(", ") : "none"],
        ["SKU fixes", fixes.length
            ? fixes.map((f) => `line ${present(f.index)}: ${present(f.original)} → ${present(f.corrected)}`).join("; ") : "none"],
        ["Errors", (run.errors || []).length ? JSON.stringify(run.errors) : "none"],
    ];
    const body = document.getElementById("cpl-run-body");
    body.innerHTML = "";
    rows.forEach(([label, value], i) => {
        const tr = el("tr");
        tr.appendChild(cell(String(i + 1), "cpl-sno"));
        tr.appendChild(cell(label));
        tr.appendChild(cell(present(value), "cpl-value"));
        body.appendChild(tr);
    });
}

const PAGE_STATUS = {
    ok: ["match", "OK"],
    retried: ["info", "Retried"],
    count_differs: ["mismatch", "Count differs"],
};

function renderPages(report) {
    const pages = report.pages || [];
    const body = document.getElementById("cpl-pages-body");
    body.innerHTML = "";
    const differs = pages.filter((p) => p.status === "count_differs").length;
    const retried = pages.filter((p) => p.retried).length;
    document.getElementById("cpl-pages-count").textContent = pages.length ? `(${pages.length} listed)` : "";
    renderStats("cpl-pages-summary", [
        ["Pages listed", pages.length],
        ["Retried", retried, retried ? "warn" : "good"],
        ["Count differs", differs, differs ? "bad" : "good"],
    ]);
    if (!pages.length) {
        fullRow(body, "meta.pages is not in this result.", 9);
        return;
    }
    pages.forEach((p, i) => {
        const [kind, label] = PAGE_STATUS[p.status] || ["info", p.status];
        const tr = el("tr");
        tr.appendChild(cell(String(i + 1), "cpl-sno"));
        tr.appendChild(cell(present(p.page)));
        tr.appendChild(cell(present(p.anchor)));
        tr.appendChild(cell(present(p.model), `cpl-value${p.status === "count_differs" ? " compare-cell-bad" : ""}`));
        tr.appendChild(cell(p.retried ? `Yes (${present(p.retry_stage)})` : "No"));
        tr.appendChild(cell(p.retried ? `${present(p.after_retry)} (${p.retry_kept ? "kept" : "not kept"})` : "—"));
        tr.appendChild(cell(present(p.final)));
        tr.appendChild(cell(badge(kind, label)));
        tr.appendChild(cell((p.retry_reasons || []).join(", "), "compare-comment"));
        body.appendChild(tr);
    });
}

// One line of detail for a review item, whatever its type carries.
function reviewDetail(item) {
    const parts = [];
    if (item.value !== undefined) parts.push(`value ${present(item.value)}`);
    if (item.candidates) parts.push(`candidates: ${item.candidates.join(", ")}`);
    if (item.reason) parts.push(String(item.reason));
    if (item.anchor_sku_count !== undefined) parts.push(`anchor ${item.anchor_sku_count}, model ${present(item.model_sku_count)}`);
    if (item.line_sum !== undefined) parts.push(`line sum ${item.line_sum}, expected ${present(item.expected)}, gap ${present(item.gap)}`);
    if (item.distributor) parts.push(String(item.distributor));
    return parts.join(" · ");
}

function renderReview(report) {
    const items = (report.run && report.run.review) || [];
    const body = document.getElementById("cpl-review-body");
    body.innerHTML = "";
    document.getElementById("cpl-review-count").textContent = `(${items.length} item${items.length === 1 ? "" : "s"})`;
    if (!items.length) {
        fullRow(body, "Nothing flagged for review.", 5);
        return;
    }
    items.forEach((item, i) => {
        const tr = el("tr");
        tr.appendChild(cell(String(i + 1), "cpl-sno"));
        tr.appendChild(cell(present(item.type), "cpl-value"));
        tr.appendChild(cell(present(item.index)));
        tr.appendChild(cell(present(item.page)));
        tr.appendChild(cell(reviewDetail(item), "compare-comment"));
        body.appendChild(tr);
    });
}

// Every field of the selected order, filtered. "counted" is Expected (filled + missing); "filled" is Actual.
function fieldStats(fields) {
    const count = (status) => fields.filter((f) => f.status === status).length;
    const filled = count("filled"), missing = count("missing");
    return { filled, missing, notCounted: count("not_counted"), expected: filled + missing };
}

function statTiles(stats) {
    return [
        ["Expected", stats.expected],
        ["Actual (filled)", stats.filled, "good"],
        ["Missing", stats.missing, stats.missing ? "warn" : "good"],
        ["Not counted", stats.notCounted],
    ];
}

function passesFieldFilter(f) {
    return fieldFilter === "all" || (fieldFilter === "counted" ? f.status !== "not_counted" : f.status === fieldFilter);
}

function fieldRow(f, serial) {
    const tr = el("tr");
    tr.appendChild(cell(String(serial), "cpl-sno"));
    tr.appendChild(cell(f.field, "cpl-value"));
    tr.appendChild(cell(f.value === "" ? "—" : f.value, `cpl-value${f.status === "missing" ? " compare-cell-bad" : ""}`));
    tr.appendChild(cell(badge(FIELD_STATUS_KIND[f.status], FIELD_STATUS_LABELS[f.status])));
    tr.appendChild(cell(f.reason, "compare-comment"));
    return tr;
}

function emptyRow(text) {
    const tr = el("tr");
    const td = cell(text, "compare-empty");
    td.colSpan = 5;
    tr.appendChild(td);
    return tr;
}

// The selected order's fields in two sections: the header, and the line items grouped per line. Each section has its
// own tiles. "counted" is Expected (filled + missing); "filled" is Actual. The two sections add up to the totals.
function renderFields() {
    const entry = reports[selected];
    const all = (entry && entry.report && entry.report.fields) || [];
    const header = all.filter((f) => f.scope === "header");
    const lines = all.filter((f) => f.scope === "line");

    const total = fieldStats(all), headerStats = fieldStats(header), lineStats = fieldStats(lines);
    // The Stage PO's own count (ExpectedExtractedField / ActualExtractedField) is narrower than the field counts: it
    // leaves out Total_Price and a null term. Shown beside them so the two numbers are not mistaken for each other.
    const stage = fieldStats(all.filter((f) => f.stage_po));
    renderStats("cpl-fields-summary", [
        ...statTiles(total).slice(0, 3),
        ["Stage PO expected", stage.expected],
        ["Stage PO actual", stage.filled, "good"],
    ]);
    document.getElementById("cpl-fields-count").textContent =
        `(header ${headerStats.filled}/${headerStats.expected} + lines ${lineStats.filled}/${lineStats.expected} = ${total.filled}/${total.expected})`;
    renderStats("cpl-header-summary", statTiles(headerStats));
    renderStats("cpl-lines-summary", statTiles(lineStats));

    // header
    const headerBody = document.getElementById("cpl-header-body");
    headerBody.innerHTML = "";
    const headerShown = header.filter(passesFieldFilter);
    document.getElementById("cpl-header-count").textContent = `(${headerStats.filled} of ${headerStats.expected} expected filled)`;
    if (!headerShown.length) headerBody.appendChild(emptyRow("No header fields at this level."));
    headerShown.forEach((f, i) => headerBody.appendChild(fieldRow(f, i + 1)));

    // line items, one group per line
    const linesBody = document.getElementById("cpl-lines-body");
    linesBody.innerHTML = "";
    const lineNumbers = [...new Set(lines.map((f) => f.line))];
    document.getElementById("cpl-lines-count").textContent =
        `(${lineNumbers.length} line${lineNumbers.length === 1 ? "" : "s"}, ${lineStats.filled} of ${lineStats.expected} expected filled)`;
    let anyShown = false;
    let serial = 0;  // runs on across the lines, so every row shown has its own number
    for (const number of lineNumbers) {
        const own = lines.filter((f) => f.line === number);
        const shown = own.filter(passesFieldFilter);
        if (!shown.length) continue;
        anyShown = true;
        const s = fieldStats(own);
        const group = el("tr", "cpl-group-row");
        const td = cell(`Line ${number}${own[0].sku ? ` · ${own[0].sku}` : ""} — ${s.filled} of ${s.expected} expected filled`);
        td.colSpan = 5;
        group.appendChild(td);
        linesBody.appendChild(group);
        for (const f of shown) linesBody.appendChild(fieldRow(f, ++serial));
    }
    if (!anyShown) linesBody.appendChild(emptyRow(lines.length ? "No line fields at this level." : "This order has no line items."));
}

const CHECKLIST_STATUS = { filled: ["match", "Filled"], empty: ["mismatch", "Empty"] };

// Every header field of the mapping sheet in the sheet's order, whatever the filters above are set to.
function renderChecklist(report) {
    const rows = report.header_checklist || [];
    const filled = rows.filter((r) => r.status === "filled").length;
    const emptyMust = rows.filter((r) => r.status === "empty" && r.requirement === "Must").length;
    document.getElementById("cpl-checklist-count").textContent = `(${filled} of ${rows.length} filled)`;
    renderStats("cpl-checklist-summary", [
        ["Header fields", rows.length],
        ["Filled", filled, "good"],
        ["Empty", rows.length - filled],
        ["Empty (Must)", emptyMust, emptyMust ? "warn" : "good"],
    ]);
    const body = document.getElementById("cpl-checklist-body");
    body.innerHTML = "";
    if (!rows.length) {
        fullRow(body, "No header fields in this result.", 8);
        return;
    }
    for (const r of rows) {
        const [kind, label] = CHECKLIST_STATUS[r.status];
        const tr = el("tr");
        tr.appendChild(cell(String(r.number), "cpl-sno"));
        tr.appendChild(cell(r.field, "cpl-value"));
        tr.appendChild(cell(r.stage_fields.length ? r.stage_fields.join(", ") : "—", "cpl-value"));
        tr.appendChild(cell(present(r.type)));
        tr.appendChild(cell(present(r.requirement)));
        tr.appendChild(cell(present(r.value), `cpl-value${r.status === "empty" && r.requirement === "Must" ? " compare-cell-bad" : ""}`));
        tr.appendChild(cell(badge(kind, label)));
        tr.appendChild(cell(r.note, "compare-comment"));
        body.appendChild(tr);
    }
}

function renderFindings() {
    const body = document.getElementById("cpl-findings-body");
    body.innerHTML = "";
    const entry = reports[selected];
    if (!entry || !entry.report) return;
    const findings = entry.report.findings.filter((f) => activeFilter === "all" || f.severity === activeFilter);
    if (!findings.length) {
        const tr = el("tr");
        const td = cell(activeFilter === "all" ? "No findings: the block matches the purchase order." : "Nothing at this level.", "compare-empty");
        td.colSpan = 4;
        tr.appendChild(td);
        body.appendChild(tr);
        return;
    }
    findings.forEach((finding, i) => {
        const tr = el("tr");
        tr.appendChild(cell(String(i + 1), "cpl-sno"));
        tr.appendChild(cell(badge(finding.severity, SEVERITY_LABELS[finding.severity] || finding.severity)));
        tr.appendChild(cell(finding.check, "cpl-value"));
        tr.appendChild(cell(finding.detail, "compare-comment"));
        body.appendChild(tr);
    });
}

// The block, flattened to one row per number or list, so each can be set beside what the payload gives.
function flatten(block) {
    const rows = {};
    if (!block) return rows;
    for (const part of ["header", "required_header"]) {
        for (const key of ["total", "filled", "empty", "empty_fields"]) rows[`${part}.${key}`] = (block[part] || {})[key];
    }
    for (const key of ["line_items", "total_fields", "filled", "empty", "empty_by_field"]) rows[`lines.${key}`] = (block.lines || {})[key];
    rows.ExpectedExtractedField = block.ExpectedExtractedField;
    rows.ActualExtractedField = block.ActualExtractedField;
    return rows;
}

function show(value) {
    if (value === undefined) return "—";
    return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function renderBlock(report) {
    const body = document.getElementById("cpl-block-body");
    body.innerHTML = "";
    const claimed = flatten(report.claimed);
    const actual = flatten(report.recomputed);
    Object.keys(actual).forEach((key, i) => {
        const same = JSON.stringify(claimed[key]) === JSON.stringify(actual[key]);
        const tr = el("tr");
        tr.appendChild(cell(String(i + 1), "cpl-sno"));
        tr.appendChild(cell(key, "cpl-value"));
        tr.appendChild(cell(show(claimed[key]), `cpl-value${same ? "" : " compare-cell-bad"}`));
        tr.appendChild(cell(show(actual[key]), "cpl-value"));
        tr.appendChild(cell(badge(same ? "match" : "mismatch", same ? "Match" : "Differs")));
        body.appendChild(tr);
    });
}

document.getElementById("cpl-run").addEventListener("click", run);
document.getElementById("cpl-clear").addEventListener("click", clearAll);
document.getElementById("cpl-field-filters").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    fieldFilter = button.dataset.filter;
    document.querySelectorAll("#cpl-field-filters button").forEach((b) => b.classList.toggle("active", b === button));
    renderFields();
});
document.getElementById("cpl-filters").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    activeFilter = button.dataset.filter;
    document.querySelectorAll("#cpl-filters button").forEach((b) => b.classList.toggle("active", b === button));
    renderFindings();
});
