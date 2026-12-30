/**
 * Yield solver view (WEBAPP.md section 6.2): bond + settlement + target
 * price form -> /api/yield, rendered exactly as the API returned it.
 *
 * A solver failure arrives as 409 with the solver's own reason in the
 * message (sections 3 and 6.2); the message is shown verbatim next to the
 * form.  The echoed bond id is rendered as text -- inert (section 5).
 */
import { collectSpec, postJSON } from "./api.js";
import { clearChildren, el, fillSelect, kvRows } from "./format.js";

const REGISTRY_FIELDS = [
  ["yd-type", "instrument_types"],
  ["yd-frequency", "frequencies"],
  ["yd-day-count", "day_counts"],
  ["yd-calendar", "calendars"],
  ["yd-bd", "business_day_conventions"],
  ["yd-conv", "yield_conventions"],
];

const DEFAULTS = {
  "yd-frequency": "2",
  "yd-day-count": "30/360",
  "yd-calendar": "weekends-only",
  "yd-bd": "Following",
};

let lastPayload = null;

export function init(meta) {
  for (const [id, key] of REGISTRY_FIELDS) {
    fillSelect(id, meta[key], DEFAULTS[id] ?? null);
  }
  document.getElementById("yd-form").addEventListener("submit", onSolve);
  document.getElementById("yd-copy").addEventListener("click", onCopy);
}

function showError(message) {
  document.getElementById("yd-error").textContent = message;
}

async function onSolve(event) {
  event.preventDefault();
  const button = document.getElementById("yd-submit");
  document.getElementById("yd-error").textContent = "";
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    const spec = collectSpec(document.getElementById("yd-form"));
    const data = await postJSON("/api/yield", spec);
    lastPayload = data;
    render(data);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    button.disabled = false;
  }
}

function render(data) {
  const out = document.getElementById("yd-out");
  clearChildren(out);
  out.appendChild(el("h3", {}, "Result"));
  out.appendChild(kvRows([
    ["Bond id", data.bond_id], // text via format.el -> inert, section 5
    ["Settlement", data.settlement],
    ["Target price", data.target_price],
    ["Yield", data.yield],
    ["Method", data.method],
    ["Iterations", data.iterations],
    ["Residual", data.residual],
    ["Converged", data.converged],
  ]));
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}