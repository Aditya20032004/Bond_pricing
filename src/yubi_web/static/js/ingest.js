/**
 * Data ingest view (WEBAPP.md section 6.6): validate pasted bonds/quotes/curve
 * text via POST /api/ingest/validate and show the row counts -- or the typed
 * error with its file/row coordinates, server message verbatim (section 6).
 *
 * The request body is assembled explicitly: uploads are text only (section
 * 5), content goes over as a JSON string and never touches a filesystem.
 */
import { postJSON } from "./api.js";
import { clearChildren, el, kvRows } from "./format.js";

let lastPayload = null;

export function init() {
  document.getElementById("ig-form").addEventListener("submit", onValidate);
  document.getElementById("ig-copy").addEventListener("click", onCopy);
}

function showError(message) {
  // The typed error (type + coordinates live in the message), verbatim.
  document.getElementById("ig-error").textContent = message;
}

async function onValidate(event) {
  event.preventDefault();
  showError("");
  const button = document.getElementById("ig-run");
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    const body = {
      kind: document.getElementById("ig-kind").value,
      format: document.getElementById("ig-format").value,
      content: document.getElementById("ig-text").value, // text only
    };
    const asOf = document.getElementById("ig-as-of").value;
    if (asOf) body.as_of = asOf;
    const maxAge = document.getElementById("ig-max-age").value;
    if (maxAge !== "") body.max_age_days = parseInt(maxAge, 10);
    const source = document.getElementById("ig-source").value;
    if (source) body.source = source;
    lastPayload = await postJSON("/api/ingest/validate", body);
    const out = document.getElementById("ig-out");
    clearChildren(out);
    out.appendChild(el("h3", {}, "Validation result"));
    out.appendChild(kvRows([
      ["Kind", lastPayload.kind],
      ["Format", lastPayload.format],
      ["Source", lastPayload.source],
      ["Rows", lastPayload.rows],
    ]));
  } catch (error) {
    showError(error.message ?? "request failed");
    clearChildren(document.getElementById("ig-out"));
  } finally {
    button.disabled = false;
  }
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}