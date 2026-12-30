/**
 * Benchmarks view (WEBAPP.md section 6.7): GET /api/bench serves the contents
 * of out/bench.json as-is, or 404 not_run -- rendered here as the "not run
 * yet" message (server text verbatim).  The endpoint never runs a benchmark.
 *
 * The renderer is generic and schema-free: dict sections become key/value
 * rows, record lists become tables with flattened column names (nested
 * timing dicts appear as parent.child columns).  Every value is displayed
 * exactly as the file holds it -- no recomputation, no formatting of API
 * numbers (section 0 rule 6, section 6).
 */
import { getJSON } from "./api.js";
import { buildTable, clearChildren, el, kvRows } from "./format.js";

let lastPayload = null;

export function init() {
  document.getElementById("bn-load").addEventListener("click", onLoad);
  document.getElementById("bn-copy").addEventListener("click", onCopy);
}

async function onLoad() {
  const button = document.getElementById("bn-load");
  const errorNode = document.getElementById("bn-error");
  const out = document.getElementById("bn-out");
  errorNode.textContent = "";
  clearChildren(out);
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    lastPayload = await getJSON("/api/bench");
    render(lastPayload, out);
  } catch (error) {
    if (error.status === 404 && error.type === "not_run") {
      // Section 6.7: the "not run yet" message -- server text verbatim.
      out.appendChild(el("p", { class: "notice" }, error.message));
    } else {
      errorNode.textContent = error.message ?? "request failed";
    }
  } finally {
    button.disabled = false;
  }
}

/** Nested dicts collapse to flat "parent.child" keys; arrays stay values. */
function flatten(record, prefix, into) {
  for (const [key, value] of Object.entries(record)) {
    const name = prefix === "" ? key : `${prefix}.${key}`;
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      flatten(value, name, into);
    } else {
      into[name] = value;
    }
  }
  return into;
}

function allNumeric(values) {
  return values.every((value) =>
    value === null || value === undefined || typeof value === "number");
}

function render(data, out) {
  for (const [section, value] of Object.entries(data)) {
    if (Array.isArray(value)) {
      const records = value.map((record) => flatten(record, "", {}));
      const headers = [];
      for (const record of records) {
        for (const key of Object.keys(record)) {
          if (!headers.includes(key)) headers.push(key);
        }
      }
      const rows = records.map((record) => headers.map((key) => record[key]));
      const numeric = new Set();
      headers.forEach((key, index) => {
        if (allNumeric(rows.map((row) => row[index]))) numeric.add(index);
      });
      out.appendChild(buildTable(section, headers, rows, numeric));
    } else if (value !== null && typeof value === "object") {
      out.appendChild(el("h3", {}, section));
      out.appendChild(kvRows(Object.entries(flatten(value, "", {}))));
    } else {
      out.appendChild(el("h3", {}, section));
      out.appendChild(el("p", {}, String(value)));
    }
  }
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}