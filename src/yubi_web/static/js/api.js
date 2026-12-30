/**
 * API transport (WEBAPP.md sections 3 and 5).
 *
 * Same-origin relative paths only -- no external URL of any kind.  Error
 * bodies follow the section-4 contract {"error": {"type", "message"}}; a
 * non-2xx response becomes an ApiError carrying the server's message
 * verbatim, so views can show it next to the form (section 6).
 */

export class ApiError extends Error {
  constructor(status, type, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.type = type;
  }
}

async function parseError(response) {
  let type = `HTTP${response.status}`;
  let message = response.statusText || "request failed";
  try {
    const body = await response.json();
    if (body && body.error) {
      if (body.error.type !== undefined) type = body.error.type;
      if (body.error.message !== undefined) message = body.error.message;
    }
  } catch (_exception) {
    // Non-JSON error body: keep the status-derived defaults above.
  }
  return new ApiError(response.status, type, message);
}

export async function getJSON(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) throw await parseError(response);
  return response.json();
}

export async function postJSON(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await parseError(response);
  return response.json();
}

// Numeric spec fields (section 2: the request body IS the CLI JSON spec).
const FLOAT_FIELDS = new Set(["face", "coupon_rate", "yield", "price", "lo", "hi"]);
const INT_FIELDS = new Set(["frequency", "ex_coupon_days", "points"]);

/**
 * Build the request spec from a <form>: every control contributes by its
 * name attribute; empty controls are omitted (server defaults apply), eom is
 * sent only when checked, and principal_fractions is a comma-separated list
 * of numbers.  Assembly only -- no arithmetic happens here (section 0 rule 6).
 */
export function collectSpec(form) {
  const spec = {};
  for (const control of form.elements) {
    const name = control.name;
    if (!name || control.disabled) continue;
    if (control.type === "submit" || control.type === "button") continue;
    if (control.type === "checkbox") {
      if (control.checked) spec[name] = true;
      continue;
    }
    const value = control.value;
    if (value === "" || value === null) continue;
    if (name === "principal_fractions") {
      const parts = value.split(",").map((part) => part.trim()).filter(Boolean);
      if (parts.length > 0) spec[name] = parts.map(Number);
      continue;
    }
    if (FLOAT_FIELDS.has(name)) spec[name] = Number(value);
    else if (INT_FIELDS.has(name)) spec[name] = parseInt(value, 10);
    else spec[name] = value;
  }
  return spec;
}