/**
 * Pricer view (WEBAPP.md section 6.1 + PHASE H4 + H5a): bond + settlement +
 * yield form -> /api/price, rendered exactly as the API returned it, plus
 * the cash-flow stacked bars (§15), the interactive price-yield line chart
 * (/api/price-yield-curve, with the current yield/price marker) and the 3D
 * price surface (/api/price-surface) with a Clean/Dirty segmented toggle.
 * Charts come from the H2/H3 modules under charts/; the legacy monolithic
 * charts.js is gone (H4).  H5a display: result numbers show 6 fixed decimals
 * (rates as percent, 4 decimals), each carrying the exact API value in its
 * title attribute; Copy JSON and form fields keep full precision (§3).  The
 * echoed bond id stays inert text (§5: no innerHTML with API or user text).
 */
import { collectSpec, postJSON } from "./api.js";
import { buildTable, clearChildren, el, fillSelect, fmtFixed, formatPercent } from "./format.js";
import { lineChart } from "./charts/line.js";
import { renderCashFlows } from "./charts/cashflow.js";
import { surface3dChart } from "./charts/surface3d.js";

const REGISTRY_FIELDS = [
  ["pr-type", "instrument_types"],
  ["pr-frequency", "frequencies"],
  ["pr-day-count", "day_counts"],
  ["pr-calendar", "calendars"],
  ["pr-bd", "business_day_conventions"],
  ["pr-yield-conv", "yield_conventions"],
];

const DEFAULTS = {
  "pr-frequency": "2",
  "pr-day-count": "30/360",
  "pr-calendar": "weekends-only",
  "pr-bd": "Following",
};

let lastPayload = null;

export function init(meta) {
  for (const [id, key] of REGISTRY_FIELDS) {
    fillSelect(id, meta[key], DEFAULTS[id] ?? null);
  }
  document.getElementById("pr-form").addEventListener("submit", onPrice);
  document.getElementById("pr-copy").addEventListener("click", onCopy);
  // H4/H5a: Clean/Dirty segmented control redraws the surface in place.
  document.getElementById("pr-sf-clean").addEventListener("click", () => setSurfaceMode("clean"));
  document.getElementById("pr-sf-dirty").addEventListener("click", () => setSurfaceMode("dirty"));
}

function showError(message) {
  // Server error message verbatim, next to the form (section 6).
  document.getElementById("pr-error").textContent = message;
}

async function onPrice(event) {
  event.preventDefault();
  const button = document.getElementById("pr-submit");
  document.getElementById("pr-error").textContent = "";
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    const spec = collectSpec(document.getElementById("pr-form"));
    const data = await postJSON("/api/price", spec);
    lastPayload = data;
    render(data);
    await renderCurve(spec);
    await renderSurface(spec);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    button.disabled = false;
  }
}

async function renderCurve(spec) {
  // Curve-range inputs carry no name attribute, so they stay out of the
  // price spec; they are read by id and sent to /api/price-yield-curve.
  const lo = Number(document.getElementById("pr-py-lo").value);
  const hi = Number(document.getElementById("pr-py-hi").value);
  const points = parseInt(document.getElementById("pr-py-points").value, 10);
  const rows = await postJSON("/api/price-yield-curve", { ...spec, lo, hi, points });
  // H4: interactive line chart from the H2 module -- dirty price vs yield,
  // exact-value tooltips come from core.js (no frontend rounding).  H5a:
  // percent axis ticks, data-range domain, no area fill, current-point marker.
  lineChart(document.getElementById("pr-py-chart"), {
    title: "Price-yield curve",
    desc: `${rows.length} engine prices across the yield range (dirty).`,
    xLabel: "yield",
    yLabel: "dirty price",
    xTickFormat: "percent",
    xDomain: "data",
    area: false,
    marker: { x: lastPayload.yield, y: lastPayload.dirty },
    series: [{ name: "dirty", points: rows.map((r) => ({ x: r.yield, y: r.dirty })) }],
  });
}

let surfaceState = null;    // last /api/price-surface response (§13b)
let surfaceMode = "clean";  // Clean/Dirty toggle (H4)
let surfaceHandle = null;   // surface chart handle (toggle redraws in place)

/** H4: POST the grid spec, then draw the surface.  The range inputs carry no
 *  name attribute (collectSpec skips them): read by id, sent as yield_lo and
 *  yield_hi -- the same grid /api/price-yield-curve uses (route docstring). */
async function renderSurface(spec) {
  const lo = Number(document.getElementById("pr-py-lo").value);
  const hi = Number(document.getElementById("pr-py-hi").value);
  const nYield = parseInt(document.getElementById("pr-sf-nyield").value, 10);
  const nTime = parseInt(document.getElementById("pr-sf-ntime").value, 10);
  surfaceState = await postJSON("/api/price-surface", {
    ...spec, yield_lo: lo, yield_hi: hi, n_yield: nYield, n_time: nTime,
  });
  drawSurface();
}

/** Draw (or update) the surface: x years to maturity, y yield, height price. */
function drawSurface() {
  if (!surfaceState) return;
  const grid = surfaceMode === "dirty" ? surfaceState.dirty : surfaceState.clean;
  const spec = {
    title: "Price surface",
    desc: `Engine prices over ${surfaceState.years_to_maturity.length} maturities x ${surfaceState.yields.length} yields (${surfaceMode}).`,
    xLabel: "years to maturity",
    yLabel: "yield",
    zLabel: "price",
    xValues: surfaceState.years_to_maturity,
    yValues: surfaceState.yields,
    grid,
    yFormat: "percent",
  };
  if (surfaceHandle) {
    surfaceHandle.update(spec); // toggle redraws in place, no re-POST
    return;
  }
  surfaceHandle = surface3dChart(document.getElementById("pr-sf-chart"), spec);
}

function setSurfaceMode(mode) {
  surfaceMode = mode;
  document.getElementById("pr-sf-clean").setAttribute("aria-pressed", String(mode === "clean"));
  document.getElementById("pr-sf-dirty").setAttribute("aria-pressed", String(mode === "dirty"));
  drawSurface();
}

/** Result rows: [label, exactValue, displayText]; the dd carries the exact
 *  API value as its title attribute (§3 display formatting only -- Copy JSON
 *  and form fields keep full precision). */
function resultRows(pairs) {
  const dl = el("dl", { class: "kv" });
  for (const [label, exact, display] of pairs) {
    dl.appendChild(el("dt", {}, label));
    dl.appendChild(el("dd", { title: String(exact) }, display));
  }
  return dl;
}

function render(data) {
  const out = document.getElementById("pr-out");
  clearChildren(out);
  out.appendChild(el("h3", {}, "Result"));
  // H5a: prices/amounts/risk show 6 fixed decimals, rates percent with 4.
  out.appendChild(resultRows([
    ["Bond id", data.bond_id, String(data.bond_id)],
    ["Settlement", data.settlement, String(data.settlement)],
    ["Yield", data.yield, formatPercent(data.yield, 4)],
    ["Clean", data.clean, fmtFixed(data.clean, 6)],
    ["Dirty", data.dirty, fmtFixed(data.dirty, 6)],
    ["Accrued", data.accrued, fmtFixed(data.accrued, 6)],
    ["Accrued amount", data.accrued_amount, fmtFixed(data.accrued_amount, 6)],
    ["Settlement amount", data.settlement_amount, fmtFixed(data.settlement_amount, 6)],
    ["w", data.w, String(data.w)],
    ["In ex-coupon period", data.in_ex_coupon, String(data.in_ex_coupon)],
  ]));
  if (data.risk) {
    out.appendChild(el("h3", {}, "Risk"));
    out.appendChild(resultRows([
      ["Macaulay", data.risk.macaulay, fmtFixed(data.risk.macaulay, 6)],
      ["Modified", data.risk.modified, fmtFixed(data.risk.modified, 6)],
      ["Convexity", data.risk.convexity, fmtFixed(data.risk.convexity, 6)],
      ["DV01", data.risk.dv01, fmtFixed(data.risk.dv01, 6)],
      ["Effective duration", data.risk.effective_duration,
        fmtFixed(data.risk.effective_duration, 6)],
      ["Elasticity", data.risk.elasticity, fmtFixed(data.risk.elasticity, 6)],
    ]));
  }
  out.appendChild(buildTable(
    "Cash flows",
    ["Date", "Amount", "Exponent"],
    data.flows.map((flow) => [flow.date, flow.amount, flow.exponent]),
    new Set([1, 2]),
  ));
  // H5a §15: stacked Coupon/Principal bars -- the server split sums to each
  // amount exactly; legend items toggle series, "Hide principal" hides the
  // top series so the coupon bars stay readable.
  renderCashFlows(document.getElementById("pr-cf-chart"), {
    title: "Cash flows",
    desc: `${data.flows.length} payments by date, coupon stacked under principal.`,
    yLabel: "amount",
    flows: data.flows,
  });
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}