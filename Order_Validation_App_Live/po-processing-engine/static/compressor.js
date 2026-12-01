const MAX_BYTES = 20 * 1024 * 1024;

// One entry per chosen file: { file, status, original, final, blob, name, note, level, target }.
// status: queued | working | done | same | error
// level: "" (use the level chosen above the table) or this file's own low | medium | high | target;
// target: the MB for this file when its own level is "target".
// est: the expected result for the settings in est.key ("level|target"):
//   { key, state: working | ready | error, size, blob, note }. It is a real compression done in the
//   background, so Compress reuses it instead of compressing the file a second time.
const LEVEL_LABELS = { low: "Low", medium: "Medium", high: "High", target: "Target size" };
let items = [];
let running = false;

const el = (id) => document.getElementById(id);

function showMessage(text, isError) {
    const box = el("comp-message");
    box.textContent = text || "";
    box.hidden = !text;
    box.classList.toggle("message-error", Boolean(isError));
}

function formatBytes(n) {
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function isPdfFile(file) {
    return file.type === "application/pdf" || /\.pdf$/i.test(file.name);
}

function addFiles(fileList) {
    if (running) return;
    const skipped = [];
    for (const file of fileList) {
        if (!isPdfFile(file)) {
            skipped.push(file.name);
            continue;
        }
        // Same file picked twice (same name, size and date) is added once.
        const dupe = items.some((i) => i.file.name === file.name && i.file.size === file.size
            && i.file.lastModified === file.lastModified);
        if (!dupe) items.push({ file, status: "queued", original: file.size, name: file.name, level: "", target: "1" });
    }
    showMessage(skipped.length ? `Skipped (not a PDF): ${skipped.join(", ")}` : "", Boolean(skipped.length));
    render();
}

// Table sort: click a column heading to sort by it, click again to reverse, a third time to go back to
// the order the files were added. Only the view is sorted; `items` keeps the order they were added in.
let sortKey = "";
let sortDir = 1; // 1 ascending, -1 descending

const STATUS_ORDER = { error: 0, queued: 1, working: 2, partial: 3, same: 4, done: 5 };
const LEVEL_ORDER = { low: 0, medium: 1, high: 2, target: 3 };

// The value a column sorts on, or null when this file has none yet (it is listed last either way).
function sortValue(item, key) {
    if (key === "name") return item.name;
    if (key === "level") {
        const { level, target } = settingsFor(item);
        // Low, Medium, High, then Target size; files on Target size are ordered by their target (MB).
        return LEVEL_ORDER[level] * 1000 + (level === "target" ? Math.min(Number(target) || 0, 999) : 0);
    }
    if (key === "original") return item.original;
    if (key === "expected") {
        const est = readyEstimate(item);
        return est ? est.size : null;
    }
    if (key === "final") return item.final != null ? item.final : null;
    if (key === "saved") {
        return item.final != null && item.original ? (1 - item.final / item.original) * 100 : null;
    }
    if (key === "status") return STATUS_ORDER[item.status];
    return null;
}

function sortedItems() {
    if (!sortKey) return items;
    const keyed = items.map((item, position) => ({ item, position, value: sortValue(item, sortKey) }));
    keyed.sort((a, b) => {
        // Files with no value (not compressed yet) stay at the bottom whichever way it is sorted.
        if (a.value === null || b.value === null) {
            if (a.value === b.value) return a.position - b.position;
            return a.value === null ? 1 : -1;
        }
        const order = typeof a.value === "string"
            ? a.value.localeCompare(b.value, undefined, { numeric: true, sensitivity: "base" })
            : a.value - b.value;
        return order !== 0 ? order * sortDir : a.position - b.position;
    });
    return keyed.map((k) => k.item);
}

function setSort(key) {
    if (sortKey !== key) {
        sortKey = key;
        sortDir = 1;
    } else if (sortDir === 1) {
        sortDir = -1;
    } else {
        sortKey = "";
        sortDir = 1;
    }
    render();
}

function updateSortHeaders() {
    for (const th of document.querySelectorAll("th[data-sort]")) {
        const active = th.dataset.sort === sortKey;
        th.classList.toggle("sorted", active);
        th.setAttribute("aria-sort", active ? (sortDir === 1 ? "ascending" : "descending") : "none");
        th.querySelector(".sort-arrow").textContent = active ? (sortDir === 1 ? " ▲" : " ▼") : "";
    }
}

function render() {
    const body = el("comp-body");
    body.innerHTML = "";
    el("comp-results").hidden = items.length === 0;
    for (const item of sortedItems()) {
        const row = document.createElement("tr");

        const name = document.createElement("td");
        name.className = "comp-name";
        name.textContent = item.file.name;
        row.appendChild(name);

        row.appendChild(levelCell(item));

        const orig = document.createElement("td");
        orig.className = "comp-num";
        orig.textContent = formatBytes(item.original);
        row.appendChild(orig);

        const expected = document.createElement("td");
        expected.className = "comp-num";
        fillExpected(expected, item);
        row.appendChild(expected);

        const final = document.createElement("td");
        final.className = "comp-num";
        final.textContent = item.final != null ? formatBytes(item.final) : "–";
        row.appendChild(final);

        const saved = document.createElement("td");
        saved.className = "comp-num";
        if (item.final != null) {
            const pct = item.original ? Math.max(0, (1 - item.final / item.original) * 100) : 0;
            saved.textContent = `${pct.toFixed(1)}%`;
        } else {
            saved.textContent = "–";
        }
        row.appendChild(saved);

        const status = document.createElement("td");
        const labels = {
            queued: "Queued", working: "Compressing…", done: "Done",
            same: "Unchanged", partial: "Target not reached", error: "Failed",
        };
        const badge = document.createElement("span");
        badge.className = `comp-badge ${item.status}`;
        badge.textContent = labels[item.status];
        status.appendChild(badge);
        if (item.note) {
            const note = document.createElement("span");
            note.className = `comp-note${item.status === "error" ? " error" : ""}`;
            note.textContent = item.note;
            status.appendChild(note);
        }
        row.appendChild(status);

        const action = document.createElement("td");
        if (item.blob) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "secondary";
            button.textContent = "Download";
            button.addEventListener("click", () => downloadBlob(item.blob, item.outName));
            action.appendChild(button);
        } else if (!running) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "secondary";
            button.textContent = "Remove";
            button.addEventListener("click", () => {
                items.splice(items.indexOf(item), 1);
                render();
            });
            action.appendChild(button);
        }
        row.appendChild(action);
        body.appendChild(row);
    }
    updateSortHeaders();
    updateControls();
    scheduleEstimates();
}

// A finished result is only current while its settings are. Changing a file's own level re-queues just that file.
function requeueItem(item) {
    if (item.status === "done" || item.status === "same" || item.status === "partial") {
        item.status = "queued";
        item.blob = null;
        item.final = null;
        item.note = "";
    }
}

// The level and target this file will be compressed with: its own if it has one, otherwise the
// level chosen above the table. `error` is set when a target size is out of range.
function settingsFor(item) {
    const own = Boolean(item.level);
    const level = own ? item.level : el("cmp-level").value;
    let target = "";
    if (level === "target") target = (own ? item.target : el("cmp-target").value).trim();
    let error = "";
    if (level === "target") {
        const mb = Number(target);
        if (!(Number.isFinite(mb) && mb > 0 && mb <= 20)) error = "Enter a target size between 0.1 and 20 MB.";
    }
    return { level, target, error };
}

function levelCell(item) {
    const cell = document.createElement("td");
    cell.className = "comp-level";
    const busy = running || item.status === "working";
    const select = document.createElement("select");
    select.disabled = busy;
    const top = el("cmp-level").value;
    const inherited = top === "target" ? "Target " + (el("cmp-target").value.trim() || "?") + " MB" : LEVEL_LABELS[top];
    const options = [["", "Same as above (" + inherited + ")"], ...Object.entries(LEVEL_LABELS)];
    for (const [value, label] of options) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        select.appendChild(option);
    }
    select.value = item.level;
    select.addEventListener("change", () => {
        item.level = select.value;
        requeueItem(item);
        render();
    });
    cell.appendChild(select);
    if (item.level === "target") {
        const box = document.createElement("input");
        box.type = "number";
        box.min = "0.1";
        box.max = "20";
        box.step = "0.1";
        box.value = item.target;
        box.disabled = busy;
        box.title = "Target size in MB";
        box.addEventListener("change", () => {
            item.target = box.value;
            requeueItem(item);
            render();
        });
        const unit = document.createElement("span");
        unit.className = "comp-unit";
        unit.textContent = "MB";
        cell.append(box, unit);
    }
    return cell;
}

function updateControls() {
    const finished = items.filter((i) => i.blob);
    const pending = items.some((i) => i.status === "queued" || i.status === "error");
    el("cmp-run").disabled = running || !pending;
    el("cmp-clear").disabled = running || items.length === 0;
    el("comp-download-all").disabled = running || finished.length === 0;
    el("cmp-level").disabled = running;
    el("cmp-target").disabled = running;

    const originalTotal = finished.reduce((sum, i) => sum + i.original, 0);
    const finalTotal = finished.reduce((sum, i) => sum + i.final, 0);
    updateSizeStats(finished, originalTotal, finalTotal);
    const summary = el("comp-summary");
    if (finished.length) {
        const pct = originalTotal ? Math.max(0, (1 - finalTotal / originalTotal) * 100) : 0;
        summary.textContent = `${finished.length} of ${items.length} compressed · `
            + `${formatBytes(originalTotal)} → ${formatBytes(finalTotal)} (${pct.toFixed(1)}% saved)`;
    } else {
        summary.textContent = `${items.length} file${items.length === 1 ? "" : "s"}`;
    }
}

// The size summary above the table: totals for every chosen file (known as soon as they are added),
// and what they come to after compression: the real size for compressed files, the expected size for
// the ones whose estimate is ready, and the original size for the rest.
function updateSizeStats(finished, finishedOriginal, finishedFinal) {
    const total = items.reduce((sum, i) => sum + i.original, 0);
    const largest = items.reduce((best, i) => (!best || i.original > best.original ? i : best), null);
    el("sz-total").textContent = formatBytes(total);
    el("sz-total-exact").textContent = `${total.toLocaleString()} bytes`;
    el("sz-count").textContent = String(items.length);
    el("sz-average").textContent = items.length ? `average ${formatBytes(Math.round(total / items.length))}` : "";
    el("sz-largest").textContent = largest ? formatBytes(largest.original) : "–";
    el("sz-largest-name").textContent = largest ? largest.name : "";

    el("foot-original").textContent = formatBytes(total);
    const estimated = items.filter((i) => i.final == null && readyEstimate(i));
    if (finished.length || estimated.length) {
        const afterAll = items.reduce((sum, i) => {
            if (i.final != null) return sum + i.final;
            const est = readyEstimate(i);
            return sum + (est ? est.size : i.original);
        }, 0);
        const overall = total ? Math.max(0, (1 - afterAll / total) * 100) : 0;
        el("sz-after").textContent = formatBytes(afterAll);
        if (finished.length === items.length) {
            el("sz-after-sub").textContent = `${overall.toFixed(1)}% saved (${formatBytes(Math.max(0, total - afterAll))})`;
        } else {
            const parts = [];
            if (finished.length) parts.push(`${finished.length} compressed`);
            if (estimated.length) parts.push(`${estimated.length} expected`);
            const left = items.length - finished.length - estimated.length;
            if (left) parts.push(`${left} not worked out yet`);
            el("sz-after-sub").textContent = `${parts.join(" · ")} · ${overall.toFixed(1)}% smaller so far`;
        }
        el("foot-expected").textContent = formatBytes(afterAll);
    } else {
        el("sz-after").textContent = "–";
        el("sz-after-sub").textContent = items.length ? "Working out expected sizes…" : "";
        el("foot-expected").textContent = "–";
    }
    // The Compressed and Saved totals only count files that have really been compressed.
    if (finished.length) {
        el("foot-final").textContent = finished.length === items.length
            ? formatBytes(finishedFinal)
            : `${formatBytes(finishedFinal)} (${finished.length} of ${items.length})`;
        const pct = finishedOriginal ? Math.max(0, (1 - finishedFinal / finishedOriginal) * 100) : 0;
        el("foot-saved").textContent = `${pct.toFixed(1)}%`;
    } else {
        el("foot-final").textContent = "–";
        el("foot-saved").textContent = "–";
    }
}

function outputName(originalName) {
    return originalName.replace(/\.pdf$/i, "") + "_compressed.pdf";
}

// One call to the server. Resolves to { blob, note } or { error }.
async function requestCompress(file, level, target) {
    const form = new FormData();
    form.append("pdf", file);
    form.append("level", level === "target" ? "low" : level);
    if (target) form.append("target_mb", target);
    try {
        const res = await fetch("/api/compress", { method: "POST", body: form });
        if (!res.ok) {
            let detail = `Server error (${res.status}).`;
            try { detail = (await res.json()).detail || detail; } catch (e) { /* not JSON */ }
            return { error: detail };
        }
        return { blob: await res.blob(), note: res.headers.get("X-PDF-Size-Note") || "" };
    } catch (err) {
        return { error: "Could not reach the server." };
    }
}

function settingsKey(item) {
    const { level, target, error } = settingsFor(item);
    return error ? "" : `${level}|${target}`;
}

// The file's estimate, if it is ready and was made for the settings the file has now.
function readyEstimate(item) {
    return item.est && item.est.state === "ready" && item.est.key === settingsKey(item) ? item.est : null;
}

// The Expected cell: the size after compression, or why there is none yet.
function fillExpected(cell, item) {
    const muted = (text) => {
        cell.textContent = text;
        cell.classList.add("comp-muted");
    };
    if (settingsFor(item).error) return muted("Enter a valid target");
    if (item.file.size > MAX_BYTES) return muted("Too large");
    const key = settingsKey(item);
    const est = item.est && item.est.key === key ? item.est : null;
    if (!est) return muted("Waiting…");
    if (est.state === "working") {
        cell.textContent = "Calculating…";
        cell.classList.add("comp-working");
        return;
    }
    if (est.state === "error") {
        muted("Not available");
        cell.title = est.note || "";
        return;
    }
    cell.textContent = formatBytes(est.size);
    const saving = item.original ? (1 - est.size / item.original) * 100 : 0;
    const change = document.createElement("span");
    change.className = "comp-pct";
    change.textContent = saving >= 0.5 ? `−${saving.toFixed(0)}%` : "no saving";
    cell.appendChild(change);
    if (est.note) cell.title = est.note;
}

function needsEstimate(item) {
    if (item.blob || item.status === "working" || item.file.size > MAX_BYTES) return false;
    const key = settingsKey(item);
    // A failed estimate is kept (with its key), so it is not retried until the settings change.
    return Boolean(key) && !(item.est && item.est.key === key);
}

async function estimateOne(item) {
    const { level, target } = settingsFor(item);
    const key = `${level}|${target}`;
    item.est = { key, state: "working" };
    render();
    const result = await requestCompress(item.file, level, target);
    // The file was removed, or its level changed, while the server was working: drop the answer.
    if (!items.includes(item) || settingsKey(item) !== key) {
        if (item.est && item.est.key === key) item.est = null;
        return;
    }
    item.est = result.error
        ? { key, state: "error", note: result.error }
        : { key, state: "ready", size: result.blob.size, blob: result.blob, note: result.note };
}

// Works out the expected size of each file in the background, one at a time (same as Compress, so the
// server is never asked for more than one at once). It stops while a real run is going; the run reuses
// every estimate that is ready.
let estimateActive = false;
let estimateDone = null;

function scheduleEstimates() {
    if (estimateActive || running) return;
    estimateActive = true;
    estimateDone = (async () => {
        try {
            for (;;) {
                if (running) break;
                const item = items.find(needsEstimate);
                if (!item) break;
                await estimateOne(item);
                render();
            }
        } finally {
            estimateActive = false;
        }
    })();
}

// Keeps a finished compression on the file.
function finishItem(item, blob, note, target) {
    item.blob = blob;
    item.final = blob.size;
    item.outName = outputName(item.file.name);
    item.note = note;
    item.status = item.final < item.original ? "done" : "same";
    // A target the PDF could not reach is a result worth flagging, not a failure.
    if (target && item.final > Number(target) * 1024 * 1024 && item.final < item.original) item.status = "partial";
}

async function compressOne(item) {
    const { level, target } = settingsFor(item);
    const key = `${level}|${target}`;
    if (item.file.size > MAX_BYTES) {
        item.status = "error";
        item.note = "File is larger than 20 MB.";
        return;
    }
    // The estimate is the same compression with the same settings: use it rather than redo the work.
    if (item.est && item.est.state === "ready" && item.est.key === key) {
        finishItem(item, item.est.blob, item.est.note, target);
        return;
    }
    item.status = "working";
    item.note = "";
    render();
    const result = await requestCompress(item.file, level, target);
    if (result.error) {
        item.status = "error";
        item.note = result.error;
        return;
    }
    finishItem(item, result.blob, result.note, target);
    item.est = { key, state: "ready", size: result.blob.size, blob: result.blob, note: result.note };
}

async function runAll() {
    // Check every file that will run before starting, so a bad target is reported up front.
    const todo = items.filter((i) => !(i.status === "done" || i.status === "same" || i.status === "partial"));
    const bad = todo.filter((i) => settingsFor(i).error);
    if (bad.length) {
        const names = bad.slice(0, 3).map((i) => i.name).join(", ") + (bad.length > 3 ? ", and " + (bad.length - 3) + " more" : "");
        return showMessage("Enter a target size between 0.1 and 20 MB for: " + names + ".", true);
    }
    running = true;
    showMessage("");
    render();
    // The background estimate stops after the file it is on; wait for it so no file is sent twice.
    if (estimateActive) await estimateDone;
    // Sequential: keeps server memory low and one failing file never blocks the others.
    for (const item of items) {
        if (item.status === "done" || item.status === "same" || item.status === "partial") continue;
        item.blob = null;
        item.final = null;
        await compressOne(item);
        render();
    }
    running = false;
    render();
    const failed = items.filter((i) => i.status === "error").length;
    if (failed) showMessage(`${failed} file${failed === 1 ? "" : "s"} could not be compressed. See the Status column.`, true);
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
    const finished = items.filter((i) => i.blob);
    if (!finished.length) return;
    const used = new Set();
    const entries = finished.map((item) => {
        // Two inputs can share a name (same file from different folders); keep both in the ZIP.
        let name = item.outName;
        for (let n = 2; used.has(name.toLowerCase()); n++) name = item.outName.replace(/\.pdf$/i, ` (${n}).pdf`);
        used.add(name.toLowerCase());
        return { name, blob: item.blob };
    });
    if (entries.length === 1) return downloadBlob(entries[0].blob, entries[0].name);
    downloadBlob(await buildZip(entries), "compressed_pdfs.zip");
}

function init() {
    const input = el("cmp-files");
    const drop = el("cmp-drop");
    input.addEventListener("change", () => {
        addFiles(input.files);
        input.value = ""; // lets the same file be chosen again after Clear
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
    drop.addEventListener("drop", (event) => addFiles(event.dataTransfer.files));
    // A PDF dropped outside the zone would otherwise make the browser navigate away to it.
    for (const type of ["dragover", "drop"]) window.addEventListener(type, (event) => event.preventDefault());

    el("cmp-run").addEventListener("click", runAll);
    el("cmp-clear").addEventListener("click", () => {
        items = [];
        showMessage("");
        render();
    });
    el("comp-download-all").addEventListener("click", downloadAll);
    for (const th of document.querySelectorAll("th[data-sort]")) {
        th.addEventListener("click", () => setSort(th.dataset.sort));
        th.addEventListener("keydown", (event) => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                setSort(th.dataset.sort);
            }
        });
    }
    // Changing the level after a run makes the finished results stale; re-queue them.
    // Only files without their own level follow it, so a file set on its own is left as it is.
    const requeue = () => {
        for (const item of items) {
            if (!item.level) requeueItem(item);
        }
        render();
    };
    el("cmp-level").addEventListener("change", () => {
        el("cmp-target-wrap").hidden = el("cmp-level").value !== "target";
        requeue();
    });
    el("cmp-target").addEventListener("change", requeue);
    render();
}

init();
