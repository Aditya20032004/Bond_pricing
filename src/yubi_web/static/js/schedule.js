/**
 * Schedule view (WEBAPP.md section 6.3): bond form -> /api/schedule, shown
 * as a captioned table straight off the engine's periods (payment date,
 * accrual start/end, coupon, principal, year fraction, remaining notional).
 *
 * Numbers are displayed exactly as returned (format.fmt); nothing is
 * recomputed in the browser (section 0 rule 6).  The echoed bond id is
 * rendered as text -- inert (section 5).
 */
import { collectSpec, postJSON } from "./api.js";
import { buildTable, clearChildren, el, fillSelect, kvRows } from "./format.js";

const REGISTRY_FIELDS = [
  ["sc-type", "instrument_types"],
  ["sc-frequency", "frequencies"],
  ["sc-day-count", "day_counts"],
  ["sc-calendar", "calendars"],
  ["sc-bd", "business_day_conventions"],
];

const DEFAULTS = {
  "sc-frequency": "2",
  "sc-day-count": "30/360",
  "sc-calendar": "weekends-only",
  "sc-bd": "Following",
};

let lastPayload = null;

export function init(meta) {
  for (const [id, key] of REGISTRY_FIELDS) {
    fillSelect(id, meta[key], DEFAULTS[id] ?? null);
  }
  document.getElementById("sc-form").addEventListener("submit", onSchedule);
  document.getElementById("sc-copy").addEventListener("click", onCopy);
}

function showError(message) {
  document.getElementById("sc-error").textContent = message;
}

async function onSchedule(event) {
  event.preventDefault();
  const button = document.getElementById("sc-submit");
  document.getElementById("sc-error").textContent = "";
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    const spec = collectSpec(document.getElementById("sc-form"));
    const data = await postJSON("/api/schedule", spec);
    lastPayload = data;
    render(data);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    button.disabled = false;
  }
}

function render(data) {
  const out = document.getElementById("sc-out");
  clearChildren(out);
  out.appendChild(kvRows([["Bond id", data.bond_id]])); // text via format.el -> inert
  out.appendChild(buildTable(
    "Coupon and principal periods",
    ["Payment date", "Accrual start", "Accrual end", "Coupon", "Principal",
     "Year fraction", "Remaining notional"],
    data.periods.map((period) => [
      period.payment_date,
      period.accrual_start,
      period.accrual_end,
      period.coupon,
      period.principal,
      period.year_fraction,
      period.remaining_notional,
    ]),
    new Set([3, 4, 5, 6]),
  ));
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}