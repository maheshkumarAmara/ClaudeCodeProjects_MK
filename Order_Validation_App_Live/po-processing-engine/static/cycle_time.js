// Cycle Time Calculator. Mirrors PO_Stage__c.Cycle_Time_Minutes__c:
//   (JSONProcessedAt__c - PDFReceivedAt__c) * 1440, blank when either time is blank.
// Runs entirely in the browser; nothing is uploaded.
(function () {
    "use strict";

    var SAMPLE =
        "PoNumber__c,Distributor_Name__c,PDFReceivedAt__c,JSONProcessedAt__c,Cycle_Time_Minutes__c\n" +
        "10000181128765,iValue Infosolutions Limited,2026-11-26T05:39:08.000+0000,2026-11-26T05:39:32.000+0000,0.4\n" +
        "SAMPLE-2,Networld Corporation,2026-11-26T09:00:00.000+0000,2026-11-26T09:07:30.000+0000,7.5\n" +
        "SAMPLE-3,Computer Gross spa,2026-11-26T10:15:00.000+0000,2026-11-26T10:28:00.000+0000,13\n" +
        "SAMPLE-4 (no processed time),,2026-11-26T11:00:00.000+0000,,\n";

    var rows = []; // last calculated rows, used by copy / download

    function $(id) { return document.getElementById(id); }

    // ---------------------------------------------------------------- Parsing

    // Splits text into rows of cells. Handles quoted CSV cells (commas, quotes, line breaks inside quotes).
    function parseTable(text) {
        var delim = text.indexOf("\t") !== -1 ? "\t" : ",";
        var out = [], row = [], cell = "", inQuotes = false, i, ch;
        for (i = 0; i < text.length; i++) {
            ch = text.charAt(i);
            if (inQuotes) {
                if (ch === '"') {
                    if (text.charAt(i + 1) === '"') { cell += '"'; i++; } else { inQuotes = false; }
                } else { cell += ch; }
            } else if (ch === '"') {
                inQuotes = true;
            } else if (ch === delim) {
                row.push(cell); cell = "";
            } else if (ch === "\n" || ch === "\r") {
                if (ch === "\r" && text.charAt(i + 1) === "\n") i++;
                row.push(cell); cell = "";
                out.push(row); row = [];
            } else { cell += ch; }
        }
        if (cell !== "" || row.length) { row.push(cell); out.push(row); }
        return out.filter(function (r) {
            return r.some(function (c) { return c.trim() !== ""; });
        });
    }

    // Returns milliseconds since epoch, or null. No time zone means UTC, so a daylight-saving change in the
    // browser's zone can never shift one side of the pair; only the difference is used.
    function parseTime(value) {
        var s = String(value == null ? "" : value).trim();
        if (!s) return null;
        var m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?\s*(Z|[+-]\d{2}:?\d{2})?$/i);
        var y, mo, d, h, mi, sec, ms, tz, ampm;
        if (m) {
            y = +m[1]; mo = +m[2]; d = +m[3]; h = +m[4]; mi = +m[5]; sec = +(m[6] || 0);
            ms = m[7] ? Math.round(+("0." + m[7]) * 1000) : 0; tz = m[8];
        } else {
            // 11/26/2026 5:39:08 AM (the Google Sheets / Excel display format)
            m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4}),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?$/i);
            if (!m) return null;
            mo = +m[1]; d = +m[2]; y = +m[3]; h = +m[4]; mi = +m[5]; sec = +(m[6] || 0); ms = 0; ampm = m[7];
            if (ampm) {
                if (h < 1 || h > 12) return null;
                h = (h % 12) + (/pm/i.test(ampm) ? 12 : 0);
            }
        }
        if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || sec > 59) return null;
        var t = Date.UTC(y, mo - 1, d, h, mi, sec, ms);
        if (new Date(t).getUTCDate() !== d) return null; // e.g. 31 Nov rolled into December
        if (tz && tz.toUpperCase() !== "Z") {
            var sign = tz.charAt(0) === "-" ? -1 : 1;
            var digits = tz.slice(1).replace(":", "");
            t -= sign * (+digits.slice(0, 2) * 60 + +digits.slice(2, 4)) * 60000;
        }
        return t;
    }

    function findColumns(header) {
        var cols = { po: -1, pdf: -1, json: -1, sf: -1, disti: -1 };
        header.forEach(function (name, i) {
            var n = name.toLowerCase().replace(/[^a-z]/g, "");
            if (cols.disti === -1 && n.indexOf("distributor") !== -1) cols.disti = i;
            else if (cols.pdf === -1 && n.indexOf("pdfreceived") !== -1) cols.pdf = i;
            else if (cols.json === -1 && n.indexOf("jsonprocessed") !== -1) cols.json = i;
            else if (cols.sf === -1 && n.indexOf("cycletime") !== -1) cols.sf = i;
            else if (cols.po === -1 && (n.indexOf("ponumber") !== -1 || n === "po")) cols.po = i;
        });
        return cols;
    }

    // ---------------------------------------------------------------- Calculation

    // Same rule as the formula field: blank when either time is blank, otherwise minutes to 2 decimals.
    function cycleMinutes(startMs, endMs) {
        if (startMs == null || endMs == null) return null;
        return Math.round(((endMs - startMs) / 60000) * 100) / 100;
    }

    function bucketOf(minutes, goal, slow) {
        if (minutes == null) return "none";
        if (minutes <= goal) return "within";
        if (minutes <= slow) return "between";
        return "slow";
    }

    var BUCKET_LABEL = {
        within: "Within goal",
        between: "Between goal and slow",
        slow: "Slow",
        none: "No cycle time"
    };

    function readNumber(id, fallback) {
        var v = parseFloat($(id).value.replace(",", "."));
        return isFinite(v) && v >= 0 ? v : fallback;
    }

    function calculate() {
        var goal = readNumber("ct-goal", 5);
        var slow = readNumber("ct-slow", 10);
        var target = readNumber("ct-target", 95);
        var table = parseTable($("ct-input").value);
        if (!table.length) { setStatus("Paste some rows first.", true); return; }

        // A header row is one whose second and third cells are not times.
        var first = table[0];
        var hasHeader = !(parseTime(first[1]) != null || parseTime(first[2]) != null);
        var cols = { po: 0, pdf: 1, json: 2, sf: -1, disti: -1 };
        if (hasHeader) {
            cols = findColumns(first);
            if (cols.pdf === -1 || cols.json === -1) {
                setStatus("Could not find the PDF received and JSON processed columns in the header.", true);
                return;
            }
            table = table.slice(1);
        } else if (first.length > 3) {
            cols.sf = 3;
        }

        rows = table.map(function (r, i) {
            var start = parseTime(r[cols.pdf]);
            var end = parseTime(r[cols.json]);
            var minutes = cycleMinutes(start, end);
            var sfRaw = cols.sf > -1 ? String(r[cols.sf] || "").trim() : "";
            var sf = sfRaw === "" ? null : parseFloat(sfRaw);
            return {
                n: i + 1,
                po: cols.po > -1 ? String(r[cols.po] || "").trim() : "",
                disti: cols.disti > -1 ? String(r[cols.disti] || "").trim() : "",
                pdf: String(r[cols.pdf] || "").trim(),
                json: String(r[cols.json] || "").trim(),
                badTime: (String(r[cols.pdf] || "").trim() !== "" && start == null) ||
                    (String(r[cols.json] || "").trim() !== "" && end == null),
                minutes: minutes,
                bucket: bucketOf(minutes, goal, slow),
                sf: sf != null && isFinite(sf) ? sf : null
            };
        });

        render(goal, slow, target, cols.sf > -1);
        var bad = rows.filter(function (r) { return r.badTime; }).length;
        setStatus(rows.length + " rows" + (bad ? ", " + bad + " with a time that could not be read" : "") + ".", bad > 0);
    }

    // ---------------------------------------------------------------- Rendering

    function setStatus(text, isWarn) {
        var el = $("ct-status");
        el.textContent = text;
        el.style.color = isWarn ? "#f0a860" : "";
    }

    function fmt(n, digits) {
        return n == null ? "—" : n.toFixed(digits);
    }

    function tile(label, value, sub, cls) {
        var d = document.createElement("div");
        d.className = "ct-tile" + (cls ? " " + cls : "");
        [["label", label], ["value", value], ["sub", sub]].forEach(function (p) {
            var s = document.createElement("div");
            s.className = p[0];
            s.textContent = p[1];
            d.appendChild(s);
        });
        return d;
    }

    function render(goal, slow, target, hasSf) {
        var measured = rows.filter(function (r) { return r.minutes != null; });
        var count = function (b) { return rows.filter(function (r) { return r.bucket === b; }).length; };
        var within = count("within"), between = count("between"), slowN = count("slow");
        var avg = measured.length
            ? measured.reduce(function (a, r) { return a + r.minutes; }, 0) / measured.length
            : null;
        var pct = measured.length ? (within / measured.length) * 100 : null;

        var tiles = $("ct-tiles");
        tiles.textContent = "";
        tiles.appendChild(tile("POs with cycle time", String(measured.length), (rows.length - measured.length) + " without (left out)"));
        tiles.appendChild(tile("Average cycle time", avg == null ? "—" : avg.toFixed(1) + " min", "dashboard rounds to 1 decimal"));
        tiles.appendChild(tile("Within goal", String(within), "≤ " + goal + " min", "ok"));
        tiles.appendChild(tile("Between", String(between), "> " + goal + " and ≤ " + slow + " min", "warn"));
        tiles.appendChild(tile("Slow", String(slowN), "> " + slow + " min", "bad"));
        tiles.appendChild(tile("% within goal", pct == null ? "—" : pct.toFixed(1) + "%",
            "target " + target + "%" + (pct == null ? "" : pct >= target ? " — met" : " — not met"),
            pct == null ? "" : pct >= target ? "ok" : "bad"));

        $("ct-sf-head").classList.toggle("hidden", !hasSf);
        var body = $("ct-table").tBodies[0];
        body.textContent = "";
        rows.forEach(function (r) {
            var tr = document.createElement("tr");
            tr.className = r.bucket;
            var cells = [
                [String(r.n), ""], [r.po, ""], [r.disti, ""], [r.pdf, ""], [r.json, ""],
                [fmt(r.minutes, 2), "num"], [BUCKET_LABEL[r.bucket], "bucket"]
            ];
            if (hasSf) {
                var differs = r.sf != null && r.minutes != null && Math.abs(r.sf - r.minutes) > 0.01;
                cells.push([r.sf == null ? "—" : String(r.sf) + (differs ? " (differs)" : ""), "num" + (differs ? " mismatch" : "")]);
            }
            cells.forEach(function (c, i) {
                var td = document.createElement("td");
                td.textContent = c[0];
                if (c[1]) td.className = c[1];
                if (r.badTime && (i === 3 || i === 4)) td.className = "mismatch"; // the two time columns
                tr.appendChild(td);
            });
            body.appendChild(tr);
        });
        $("ct-results").classList.remove("hidden");
    }

    // ---------------------------------------------------------------- Export

    function exportRows(sep) {
        var head = ["PO number", "Distributor name", "PDF received", "JSON processed", "Cycle time (min)", "Bucket"];
        var lines = [head].concat(rows.map(function (r) {
            return [r.po, r.disti, r.pdf, r.json, r.minutes == null ? "" : String(r.minutes), BUCKET_LABEL[r.bucket]];
        }));
        return lines.map(function (l) {
            return l.map(function (c) {
                return sep === "," && /[",\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c;
            }).join(sep);
        }).join("\n");
    }

    function copyTsv() {
        var text = exportRows("\t");
        var done = function () { setStatus("Copied " + rows.length + " rows.", false); };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, function () { setStatus("Copy was blocked by the browser.", true); });
        } else { setStatus("Copy is not available in this browser.", true); }
    }

    function downloadCsv() {
        var blob = new Blob([exportRows(",")], { type: "text/csv" });
        var a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "po-cycle-time.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    }

    // ---------------------------------------------------------------- Fetch from Salesforce

    function pad(n) { return (n < 10 ? "0" : "") + n; }

    // A datetime-local value (YYYY-MM-DDTHH:MM) for a Date, in the browser's own zone.
    function localValue(d) {
        return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
            "T" + pad(d.getHours()) + ":" + pad(d.getMinutes());
    }

    // Start of today (00:00) to start of tomorrow (00:00), as typed wall-clock times.
    function setToday() {
        var start = new Date();
        start.setHours(0, 0, 0, 0);
        var end = new Date(start);
        end.setDate(end.getDate() + 1);
        $("ct-from").value = localValue(start);
        $("ct-to").value = localValue(end);
    }

    function csvCell(v) {
        var s = v == null ? "" : String(v);
        return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }

    // Turns the records into the same CSV the paste box takes, so the calculation below is the only code path.
    function recordsToCsv(records) {
        var head = ["PoNumber__c", "Distributor_Name__c", "PDFReceivedAt__c", "JSONProcessedAt__c", "Cycle_Time_Minutes__c"];
        var lines = [head.join(",")].concat(records.map(function (r) {
            return [r.po_number, r.distributor, r.pdf_received_at, r.json_processed_at, r.cycle_time_minutes].map(csvCell).join(",");
        }));
        return lines.join("\n");
    }

    function loadOrgs() {
        var select = $("ct-org");
        fetch("/api/salesforce/orgs").then(function (res) {
            if (!res.ok) throw new Error("HTTP " + res.status);
            return res.json();
        }).then(function (data) {
            Object.keys(data.orgs).forEach(function (alias) {
                var opt = document.createElement("option");
                opt.value = alias;
                opt.textContent = data.orgs[alias] + " (" + alias + ")";
                if (alias === data["default"]) opt.selected = true;
                select.appendChild(opt);
            });
        }).catch(function () {
            // The fetch panel is optional: pasting still works without it.
            var opt = document.createElement("option");
            opt.textContent = "Orgs unavailable";
            opt.value = "";
            select.appendChild(opt);
            $("ct-fetch-btn").disabled = true;
        });
    }

    function fetchFromSalesforce() {
        var from = $("ct-from").value, to = $("ct-to").value;
        if (!from || !to) { setStatus("Pick both a From and a To date and time.", true); return; }
        var btn = $("ct-fetch-btn");
        var params = new URLSearchParams({
            start: from,
            end: to,
            tz: $("ct-tz").value,
            org: $("ct-org").value,
            distributor: $("ct-distributor").value.trim()
        });
        btn.disabled = true;
        setStatus("Fetching from Salesforce…", false);
        fetch("/api/salesforce/po-cycle-times?" + params.toString()).then(function (res) {
            return res.json().then(function (body) {
                if (!res.ok) throw new Error(body && body.detail ? body.detail : "HTTP " + res.status);
                return body;
            });
        }).then(function (data) {
            $("ct-soql").textContent = data.soql;
            $("ct-soql-details").classList.remove("hidden");
            if (!data.records.length) {
                rows = [];
                $("ct-results").classList.add("hidden");
                $("ct-input").value = "";
                setStatus("No POs were finished in that range (" + data.org + ").", true);
                return;
            }
            $("ct-input").value = recordsToCsv(data.records);
            calculate();
            var note = data.truncated ? " Showing the first " + data.max_rows + " only; narrow the range." : "";
            setStatus("Fetched " + data.records.length + " POs from " + data.org + "." + note, data.truncated);
        }).catch(function (err) {
            setStatus(err.message || "Could not fetch from Salesforce.", true);
        }).then(function () {
            btn.disabled = false;
        });
    }

    // ---------------------------------------------------------------- Wiring

    setToday();
    loadOrgs();
    $("ct-fetch-btn").addEventListener("click", fetchFromSalesforce);
    $("ct-today-btn").addEventListener("click", setToday);
    $("ct-calc-btn").addEventListener("click", calculate);
    $("ct-sample-btn").addEventListener("click", function () { $("ct-input").value = SAMPLE; calculate(); });
    $("ct-clear-btn").addEventListener("click", function () {
        $("ct-input").value = "";
        rows = [];
        $("ct-results").classList.add("hidden");
        setStatus("", false);
    });
    $("ct-copy-btn").addEventListener("click", copyTsv);
    $("ct-download-btn").addEventListener("click", downloadCsv);
    $("ct-file").addEventListener("change", function (e) {
        var file = e.target.files && e.target.files[0];
        if (!file) return;
        if (file.size > 20 * 1024 * 1024) { setStatus("File is larger than 20 MB.", true); return; }
        var reader = new FileReader();
        reader.onload = function () { $("ct-input").value = String(reader.result); calculate(); };
        reader.onerror = function () { setStatus("Could not read the file.", true); };
        reader.readAsText(file);
        e.target.value = "";
    });
    ["ct-goal", "ct-slow", "ct-target"].forEach(function (id) {
        $(id).addEventListener("change", function () { if (rows.length) calculate(); });
    });
})();
