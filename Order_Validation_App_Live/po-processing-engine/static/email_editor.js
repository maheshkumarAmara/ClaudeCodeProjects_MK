const MAX_BYTES = 20 * 1024 * 1024;
// Same shape the server accepts for a new address: one address, nothing else in the box.
const EMAIL_RE = /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$/;

// One entry per PDF: { file, state, emails, note, blob, outName, stamp }.
//   state: scanning | ready | noemail | error | working | done | skipped
//   emails: [{ address, pages, count }] found in this PDF (from /api/email-editor/scan)
//   stamp: the changes (JSON) the blob was made for, so a later edit marks it out of date
let files = [];
// One entry per distinct address across all the PDFs: { address, pdfs, count, value }.
// value is what is typed in the box; an edit applies to every PDF that has the address.
let rows = [];
let busy = false;
// The file whose preview is on screen, and the changes it was made for.
let previewing = null;

const el = (id) => document.getElementById(id);

function showMessage(text, isError) {
    const box = el("ee-message");
    box.textContent = text || "";
    box.hidden = !text;
    box.classList.toggle("message-error", Boolean(isError));
}

function isPdfFile(f) {
    return f.type === "application/pdf" || /\.pdf$/i.test(f.name);
}

function plural(n, word) {
    return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function rowState(row) {
    const value = row.value.trim();
    if (value === row.address) return "same";
    if (!value) return "blank";
    return EMAIL_RE.test(value) ? "changed" : "invalid";
}

// The addresses found across every PDF, each once, in first-seen order. Typed values survive a re-count
// (adding a PDF must not wipe what was already typed).
function rebuildRows() {
    const typed = new Map(rows.map((r) => [r.address, r.value]));
    const byAddress = new Map();
    for (const f of files) {
        for (const e of f.emails || []) {
            const row = byAddress.get(e.address) || { address: e.address, pdfs: 0, count: 0, value: typed.get(e.address) ?? e.address };
            row.pdfs += 1;
            row.count += e.count;
            byAddress.set(e.address, row);
        }
    }
    rows = [...byAddress.values()];
}

function whereText(row) {
    // Every PDF that was read, whether or not it held an address; one that failed to read has no say.
    const total = files.filter((f) => f.state !== "error" && f.state !== "scanning").length;
    return total > 1
        ? `${plural(row.pdfs, "PDF")} of ${total} · ${plural(row.count, "time")}`
        : plural(row.count, "time");
}

// The changes to send: only the addresses that were changed (the rest stay exactly as printed).
function changedMapping() {
    const mapping = {};
    for (const row of rows) {
        if (rowState(row) === "changed") mapping[row.address] = row.value.trim();
    }
    return mapping;
}

// What changes in one PDF: the shared edits, limited to the addresses that PDF contains.
function mappingFor(f) {
    const all = changedMapping();
    const mine = {};
    for (const e of f.emails || []) {
        if (all[e.address] !== undefined) mine[e.address] = all[e.address];
    }
    return mine;
}

function stampOf(mapping) {
    return JSON.stringify(Object.entries(mapping).sort());
}

// A generated PDF is only current while the edits it was made from are. An edit that does not touch
// this PDF's addresses leaves its result as it is.
function isStale(f) {
    return Boolean(f.blob) && f.stamp !== stampOf(mappingFor(f));
}

function outName(f) {
    return f.file.name.replace(/\.pdf$/i, "") + "_emails.pdf";
}

function render() {
    renderAddresses();
    renderFiles();
    updateControls();
}

function renderAddresses() {
    const body = el("ee-body");
    body.innerHTML = "";
    el("ee-results").hidden = files.length === 0;
    for (const row of rows) {
        const tr = document.createElement("tr");

        const old = document.createElement("td");
        old.className = "ee-old";
        old.textContent = row.address;
        tr.appendChild(old);

        const where = document.createElement("td");
        where.className = "ee-where";
        where.textContent = whereText(row);
        tr.appendChild(where);

        const cell = document.createElement("td");
        cell.className = "ee-new";
        const input = document.createElement("input");
        input.type = "email";
        input.value = row.value;
        input.spellcheck = false;
        input.setAttribute("aria-label", `New address for ${row.address}`);
        const note = document.createElement("span");
        note.className = "ee-error";
        note.hidden = true;
        const paint = () => {
            const state = rowState(row);
            input.classList.toggle("changed", state === "changed");
            input.classList.toggle("invalid", state === "invalid" || state === "blank");
            note.hidden = state !== "invalid" && state !== "blank";
            note.textContent = state === "blank" ? "Enter an address, or reset this row." : "Not a valid email address.";
        };
        input.addEventListener("input", () => {
            row.value = input.value;
            paint();
            // Only the file list and the buttons depend on the value; the box being typed in stays put.
            renderFiles();
            updateControls();
            markPreviewStale();
        });
        cell.append(input, note);
        tr.appendChild(cell);

        const reset = document.createElement("td");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = "Reset";
        button.addEventListener("click", () => {
            row.value = row.address;
            input.value = row.address;
            paint();
            renderFiles();
            updateControls();
            markPreviewStale();
        });
        reset.appendChild(button);
        tr.appendChild(reset);

        body.appendChild(tr);
        paint();
    }
}

const STATUS = {
    scanning: ["Reading…", "working"],
    ready: ["Ready", "queued"],
    noemail: ["No addresses", "same"],
    error: ["Failed", "error"],
    working: ["Generating…", "working"],
    done: ["Done", "done"],
    skipped: ["Unchanged", "same"],
    stale: ["Out of date", "partial"],
};

function statusOf(f) {
    if (f.state === "done" && isStale(f)) return "stale";
    return f.state;
}

function renderFiles() {
    const body = el("ee-files-body");
    body.innerHTML = "";
    el("ee-files-card").hidden = files.length === 0;
    const changedCount = Object.keys(changedMapping()).length;
    for (const f of files) {
        const tr = document.createElement("tr");

        const name = document.createElement("td");
        name.className = "ee-old";
        name.textContent = f.file.name;
        tr.appendChild(name);

        const found = document.createElement("td");
        found.className = "ee-where";
        found.textContent = f.emails ? String(f.emails.length) : "–";
        tr.appendChild(found);

        const change = document.createElement("td");
        change.className = "ee-where";
        const mine = Object.keys(mappingFor(f)).length;
        change.textContent = f.emails && f.emails.length ? (changedCount ? plural(mine, "address") : "–") : "–";
        tr.appendChild(change);

        const status = document.createElement("td");
        const [label, kind] = STATUS[statusOf(f)];
        const badge = document.createElement("span");
        badge.className = `comp-badge ${kind}`;
        badge.textContent = label;
        status.appendChild(badge);
        if (f.note) {
            const note = document.createElement("span");
            note.className = `comp-note${f.state === "error" ? " error" : ""}`;
            note.textContent = f.note;
            status.appendChild(note);
        }
        tr.appendChild(status);

        const actions = document.createElement("td");
        actions.className = "ee-file-actions";
        const canWork = !busy && f.emails && f.emails.length && f.state !== "scanning";
        const previewButton = document.createElement("button");
        previewButton.type = "button";
        previewButton.className = "secondary";
        previewButton.textContent = "Preview";
        previewButton.disabled = !canWork || mine === 0 || hasProblems();
        previewButton.addEventListener("click", () => previewFile(f));
        actions.appendChild(previewButton);
        if (f.blob && !isStale(f)) {
            const download = document.createElement("button");
            download.type = "button";
            download.className = "secondary";
            download.textContent = "Download";
            download.addEventListener("click", () => downloadBlob(f.blob, f.outName));
            actions.appendChild(download);
        }
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "secondary";
        remove.textContent = "Remove";
        remove.disabled = busy;
        remove.addEventListener("click", () => removeFile(f));
        actions.appendChild(remove);
        tr.appendChild(actions);

        body.appendChild(tr);
    }
    const ready = files.filter((f) => f.emails).length;
    el("ee-files-summary").textContent = files.length === ready
        ? plural(files.length, "file")
        : `${ready} of ${files.length} read`;
}

function hasProblems() {
    return rows.some((r) => ["invalid", "blank"].includes(rowState(r)));
}

function updateControls() {
    const states = rows.map(rowState);
    const changed = states.filter((s) => s === "changed").length;
    const problems = hasProblems();
    const touched = files.filter((f) => f.emails && f.emails.length && Object.keys(mappingFor(f)).length).length;
    const pending = files.filter((f) => f.emails && f.emails.length && Object.keys(mappingFor(f)).length
        && (!f.blob || isStale(f))).length;
    const finished = files.filter((f) => f.blob && !isStale(f));
    el("ee-generate").disabled = busy || changed === 0 || problems || pending === 0;
    el("ee-generate").textContent = pending > 1 ? `Generate ${pending} PDFs` : "Generate PDF";
    el("ee-download-all").disabled = busy || finished.length === 0;
    el("ee-reset").disabled = busy || rows.length === 0;
    el("ee-clear").disabled = busy;
    el("ee-summary").textContent = rows.length
        ? `${rows.length} found in ${plural(files.filter((f) => f.emails && f.emails.length).length, "PDF")} · ${changed} to change`
          + (changed ? ` · ${plural(touched, "PDF")} affected` : "")
        : "";
}

function resetAll() {
    for (const row of rows) row.value = row.address;
    markPreviewStale();
    render();
}

// The preview shows the PDF as it was when Preview was clicked. Once its addresses change it no longer
// matches what Generate would deliver, so say so rather than leave it looking current.
function markPreviewStale() {
    if (el("pdf-preview-container").hidden || !previewing) return;
    el("ee-stale").hidden = stampOf(mappingFor(previewing.file)) === previewing.stamp;
}

function hidePreview() {
    previewing = null;
    el("pdf-preview-container").hidden = true;
    el("pdf-preview-pages").replaceChildren();
    el("ee-stale").hidden = true;
}

function removeFile(f) {
    if (busy) return;
    files = files.filter((x) => x !== f);
    if (previewing && previewing.file === f) hidePreview();
    rebuildRows();
    showMessage("");
    render();
}

function clearAll() {
    files = [];
    rows = [];
    hidePreview();
    showMessage("");
    render();
}

async function errorDetail(res) {
    let detail = `Server error (${res.status}).`;
    try { detail = (await res.json()).detail || detail; } catch (e) { /* not JSON */ }
    return detail;
}

// Adds PDFs and reads each one's addresses, one at a time so the server is never asked for more than one.
async function addFiles(chosen) {
    if (busy) return;
    const skipped = [];
    const added = [];
    for (const file of chosen) {
        if (!isPdfFile(file)) {
            skipped.push(`${file.name} (not a PDF)`);
        } else if (file.size > MAX_BYTES) {
            skipped.push(`${file.name} (larger than 20 MB)`);
        } else if (files.some((f) => f.file.name === file.name && f.file.size === file.size && f.file.lastModified === file.lastModified)) {
            skipped.push(`${file.name} (already added)`);
        } else {
            const entry = { file, state: "scanning", emails: null, note: "", blob: null, outName: "", stamp: "" };
            files.push(entry);
            added.push(entry);
        }
    }
    showMessage(skipped.length ? `Skipped: ${skipped.join(", ")}` : "", Boolean(skipped.length));
    if (!added.length) return render();
    busy = true;
    render();
    for (const entry of added) {
        await scanFile(entry);
        rebuildRows();
        render();
    }
    busy = false;
    render();
    const empty = added.filter((f) => f.state === "noemail").length;
    const failed = added.filter((f) => f.state === "error").length;
    if (failed || empty) {
        const parts = [];
        if (failed) parts.push(`${plural(failed, "PDF")} could not be read`);
        if (empty) parts.push(`${plural(empty, "PDF")} had no email addresses (a scan has no text to read)`);
        showMessage(`${parts.join("; ")}. See the Status column.`, true);
    }
}

async function scanFile(entry) {
    const form = new FormData();
    form.append("pdf", entry.file);
    try {
        const res = await fetch("/api/email-editor/scan", { method: "POST", body: form });
        if (!res.ok) {
            entry.state = "error";
            entry.emails = [];
            entry.note = await errorDetail(res);
            return;
        }
        entry.emails = (await res.json()).emails;
        entry.state = entry.emails.length ? "ready" : "noemail";
    } catch (err) {
        entry.state = "error";
        entry.emails = [];
        entry.note = "Could not reach the server.";
    }
}

// Fetches a PDF from a Google Drive link on the server, then adds it exactly like a chosen file, so the
// scan, preview and download steps are the same for both. The file must be shared as "Anyone with the link".
async function loadDriveLink() {
    if (busy) return;
    const link = el("ee-drive-link").value.trim();
    if (!link) return showMessage("Paste a Google Drive link first.", true);
    const button = el("ee-drive-load");
    busy = true;
    button.disabled = true;
    button.textContent = "Fetching…";
    showMessage("");
    let chosen = null;
    try {
        const form = new FormData();
        form.append("link", link);
        const res = await fetch("/api/email-editor/drive", { method: "POST", body: form });
        if (!res.ok) {
            showMessage(await errorDetail(res), true);
        } else {
            let name = "drive-file.pdf";
            try { name = decodeURIComponent(res.headers.get("X-File-Name") || name); } catch (e) { /* keep the default */ }
            chosen = new File([await res.blob()], name, { type: "application/pdf" });
        }
    } catch (err) {
        showMessage("Could not reach the server.", true);
    }
    busy = false;
    button.disabled = false;
    button.textContent = "Load from Drive";
    if (chosen) {
        const before = files.length;
        await addFiles([chosen]);
        if (files.length > before) el("ee-drive-link").value = "";
    }
}

function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function requestBody(f, mapping) {
    const form = new FormData();
    form.append("pdf", f.file);
    form.append("mapping", JSON.stringify(mapping));
    return form;
}

async function previewFile(f) {
    if (busy) return;
    const mapping = mappingFor(f);
    if (!Object.keys(mapping).length) return;
    busy = true;
    showMessage("");
    render();
    try {
        // Page images, not the PDF in an <iframe>: this page can run inside Streamlit's sandboxed
        // iframe, where Chrome blocks its PDF viewer.
        const res = await fetch("/api/email-editor/preview", { method: "POST", body: requestBody(f, mapping) });
        if (!res.ok) {
            showMessage(`${f.file.name}: ${await errorDetail(res)}`, true);
        } else {
            const { pages } = await res.json();
            el("pdf-preview-pages").replaceChildren(...pages.map((data, index) => {
                const img = document.createElement("img");
                img.src = `data:image/png;base64,${data}`;
                img.alt = `${f.file.name}, page ${index + 1} of ${pages.length}`;
                return img;
            }));
            previewing = { file: f, stamp: stampOf(mapping) };
            el("ee-preview-name").textContent = f.file.name;
            el("ee-stale").hidden = true;
            el("pdf-preview-container").hidden = false;
            el("pdf-preview-container").scrollIntoView({ behavior: "smooth", block: "nearest" });
            showMessage("Preview updated. Nothing has been downloaded yet.");
        }
    } catch (err) {
        showMessage("Could not reach the server.", true);
    }
    busy = false;
    render();
}

// Generates every PDF the edits touch (one request each, in turn). PDFs the edits do not touch are not
// rewritten. A PDF that fails does not stop the others.
async function generate() {
    if (busy) return;
    const todo = files.filter((f) => f.emails && f.emails.length && Object.keys(mappingFor(f)).length && (!f.blob || isStale(f)));
    if (!todo.length) return;
    busy = true;
    showMessage("");
    for (const f of files) {
        if (f.emails && f.emails.length && !Object.keys(mappingFor(f)).length) {
            f.state = "skipped";
            f.note = "None of its addresses were changed.";
        }
    }
    let failed = 0;
    for (const f of todo) {
        const mapping = mappingFor(f);
        f.state = "working";
        f.note = "";
        f.blob = null;
        el("ee-generate").textContent = `Generating ${todo.indexOf(f) + 1} of ${todo.length}…`;
        render();
        try {
            const res = await fetch("/api/email-editor/apply", { method: "POST", body: requestBody(f, mapping) });
            if (!res.ok) {
                f.state = "error";
                f.note = await errorDetail(res);
                failed += 1;
            } else {
                f.blob = await res.blob();
                f.outName = outName(f);
                f.stamp = stampOf(mapping);
                f.state = "done";
                f.note = `${plural(Object.keys(mapping).length, "address")} changed`;
            }
        } catch (err) {
            f.state = "error";
            f.note = "Could not reach the server.";
            failed += 1;
        }
    }
    busy = false;
    render();
    const done = todo.length - failed;
    showMessage(
        failed
            ? `${plural(done, "PDF")} generated, ${failed} failed. See the Status column.`
            : `${plural(done, "PDF")} generated. Nothing has been downloaded yet: use Download on a file, or Download all (ZIP).`,
        Boolean(failed),
    );
}

// ── Minimal store-only ZIP writer (PDFs are already compressed, so no deflate is needed) ──
const CRC_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
    }
    return table;
})();

function crc32(bytes) {
    let crc = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
}

function dosDateTime(date) {
    const time = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
    const day = ((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
    return { time, day };
}

async function buildZip(entries) {
    const encoder = new TextEncoder();
    const { time, day } = dosDateTime(new Date());
    const parts = [];
    const central = [];
    let offset = 0;
    for (const entry of entries) {
        const nameBytes = encoder.encode(entry.name);
        const data = new Uint8Array(await entry.blob.arrayBuffer());
        const crc = crc32(data);

        const local = new DataView(new ArrayBuffer(30));
        local.setUint32(0, 0x04034b50, true);
        local.setUint16(4, 20, true);
        local.setUint16(6, 0x0800, true); // UTF-8 file names
        local.setUint16(8, 0, true); // stored
        local.setUint16(10, time, true);
        local.setUint16(12, day, true);
        local.setUint32(14, crc, true);
        local.setUint32(18, data.length, true);
        local.setUint32(22, data.length, true);
        local.setUint16(26, nameBytes.length, true);
        local.setUint16(28, 0, true);
        parts.push(local.buffer, nameBytes, data);

        const dir = new DataView(new ArrayBuffer(46));
        dir.setUint32(0, 0x02014b50, true);
        dir.setUint16(4, 20, true);
        dir.setUint16(6, 20, true);
        dir.setUint16(8, 0x0800, true);
        dir.setUint16(10, 0, true);
        dir.setUint16(12, time, true);
        dir.setUint16(14, day, true);
        dir.setUint32(16, crc, true);
        dir.setUint32(20, data.length, true);
        dir.setUint32(24, data.length, true);
        dir.setUint16(28, nameBytes.length, true);
        dir.setUint32(42, offset, true);
        central.push(dir.buffer, nameBytes);

        offset += 30 + nameBytes.length + data.length;
    }
    const centralSize = central.reduce((sum, part) => sum + part.byteLength, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, entries.length, true);
    end.setUint16(10, entries.length, true);
    end.setUint32(12, centralSize, true);
    end.setUint32(16, offset, true);
    return new Blob([...parts, ...central, end.buffer], { type: "application/zip" });
}

async function downloadAll() {
    const finished = files.filter((f) => f.blob && !isStale(f));
    if (!finished.length) return;
    const used = new Set();
    const entries = finished.map((f) => {
        // Two inputs can share a name (same file from different folders); keep both in the ZIP.
        let name = f.outName;
        for (let n = 2; used.has(name.toLowerCase()); n++) name = f.outName.replace(/\.pdf$/i, ` (${n}).pdf`);
        used.add(name.toLowerCase());
        return { name, blob: f.blob };
    });
    if (entries.length === 1) return downloadBlob(entries[0].blob, entries[0].name);
    downloadBlob(await buildZip(entries), "edited_pdfs.zip");
    const skipped = files.length - finished.length;
    if (skipped) showMessage(`${plural(finished.length, "PDF")} in the ZIP. ${plural(skipped, "file")} left out (not generated, unchanged or out of date).`);
}

function init() {
    const input = el("ee-file");
    const drop = el("ee-drop");
    input.addEventListener("change", () => {
        addFiles([...input.files]);
        input.value = ""; // lets the same file be chosen again
    });
    for (const type of ["dragenter", "dragover"]) {
        drop.addEventListener(type, (event) => {
            event.preventDefault();
            drop.classList.add("dragging");
        });
    }
    for (const type of ["dragleave", "drop"]) {
        drop.addEventListener(type, (event) => {
            event.preventDefault();
            drop.classList.remove("dragging");
        });
    }
    drop.addEventListener("drop", (event) => addFiles([...event.dataTransfer.files]));
    // A PDF dropped outside the zone would otherwise make the browser navigate away to it.
    for (const type of ["dragover", "drop"]) window.addEventListener(type, (event) => event.preventDefault());

    el("ee-drive-load").addEventListener("click", loadDriveLink);
    el("ee-drive-link").addEventListener("keydown", (event) => {
        if (event.key === "Enter") loadDriveLink();
    });

    el("ee-generate").addEventListener("click", generate);
    el("ee-download-all").addEventListener("click", downloadAll);
    el("ee-reset").addEventListener("click", resetAll);
    el("ee-clear").addEventListener("click", clearAll);
    render();
}

init();
