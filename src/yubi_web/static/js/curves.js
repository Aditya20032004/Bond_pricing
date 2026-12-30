/**
 * Curves view (WEBAPP.md §6.5 + §12a/§13c + PHASE H4): bond + settlement form
 * -> /api/curve-price, zero-curve / discount-factor charts, Z-spread solver,
 * corpus pricing with analytics.
 *
 * H4 decisions:
 *   - No client-side curve parsing: the textarea text is sent as-is together
 *     with curve_format -- "json" iff the first non-space character is [ or {,
 *     otherwise "csv" (curveFormat).  marketdata.parse_curve_text on the
 *     server does the parsing and every parse/validation message arrives
 *     verbatim (§0 rule 6); the old parseCurveText parser is gone.
 *   - One POST /api/curve-discount-factors per plot draws BOTH charts: the
 *     engine's parsed `nodes` are the zero-curve line (markers on the nodes)
 *     and `points` are the discount-factor line, so the two never drift.
 *     Both draw automatically after Load sample curve and Plot curve.
 *   - Bond-on-curve cash flows are grouped bars (amount vs present value)
 *     from curve-price's curve_flows (§13c: sum(pv) == dirty).
 *   - Corpus analytics render into #cv-analytics via curve-corpus.js: summary
 *     cards, Z-spread histogram, Z-vs-maturity scatter, bonds-against-the-zero-
 *     curve scatter (zero curve as overlay line) and a 3D scatter with a
 *     colour-by select; dot clicks select the bond through state.js.
 *
 * Registry selects are filled from /api/meta; every number passes through
 * format.fmt untouched (no frontend arithmetic beyond chart scaling).
 */
import { collectSpec, getJSON, postJSON } from "./api.js";
import { clearChildren, fillSelect } from "./format.js";
import { lineChart } from "./charts/line.js";
import { groupedBars } from "./charts/bars.js";
import { renderPrice, renderZSpread } from "./curve-results.js";
import { runCorpus } from "./curve-corpus.js";

// cv-rate-unit is NOT registry-driven: decimal/percent/bps are static options
// in index.html (same as the Pricer form).  Every key below must exist in
// /api/meta -- pinned by tests/web/test_meta_registry.py.
const REGISTRY_FIELDS = [
  ["cv-type", "instrument_types"],
  ["cv-frequency", "frequencies"],
  ["cv-day-count", "day_counts"],
  ["cv-calendar", "calendars"],
  ["cv-bd", "business_day_conventions"],
];

// Same defaults convention as yield.js / schedule.js / pricer.js.
const DEFAULTS = {
  "cv-frequency": "2",
  "cv-day-count": "30/360",
  "cv-calendar": "weekends-only",
  "cv-bd": "Following",
};

let nodes = [];          // engine-parsed {tenor_years, zero_rate} of the last plot
let lastCurveText = "";  // textarea text the last plot used (interp refetches it)
let lastPayload = null;  // last response, for Copy JSON (§6)

export function init(meta) {
  for (const [id, key] of REGISTRY_FIELDS) {
    fillSelect(id, meta[key], DEFAULTS[id] ?? null);
  }
  document.getElementById("cv-form").addEventListener("submit", onPrice);
  document.getElementById("cv-z").addEventListener("click", onZSpread);
  document.getElementById("cv-copy").addEventListener("click", onCopy);
  document.getElementById("cv-sample").addEventListener("click", onLoadSample);
  document.getElementById("cv-plot").addEventListener("click", onPlot);
  document.getElementById("cv-corpus").addEventListener("click", onCorpus);
  // H4: no input listener -- charts draw on Load sample curve / Plot curve only.
  document.getElementById("cv-file").addEventListener("change", onFileChange);
  document.getElementById("cv-interp").addEventListener("change", () => {
    // DFs come from the engine; refetch the plotted text with the new mode.
    if (lastCurveText.trim() !== "") plotFromText(lastCurveText);
  });
}

/**
 * H4 curve_format for raw text: "json" iff the first non-space character is
 * [ or {, otherwise "csv".  Exported for the static-contract node test.
 */
export function curveFormat(text) {
  const trimmed = String(text ?? "").trim();
  return trimmed.startsWith("[") || trimmed.startsWith("{") ? "json" : "csv";
}

function showError(message) {
  document.getElementById("cv-error").textContent = message ?? "";
}

/**
 * Plot the raw text: one discount-factor request draws both charts (its
 * `nodes` are the engine's parse of the same text, its `points` the DFs).
 * Returns true when a plot happened; server messages stay verbatim (§12a).
 */
async function plotFromText(text) {
  showError("");
  if (text.trim() === "") {
    nodes = [];
    lastCurveText = "";
    clearChildren(document.getElementById("cv-zero-chart"));
    clearChildren(document.getElementById("cv-df-chart"));
    showError("paste or upload curve text first");
    return false;
  }
  lastCurveText = text;
  try {
    const data = await postJSON("/api/curve-discount-factors", {
      curve_text: text,
      curve_format: curveFormat(text),
      interp: document.getElementById("cv-interp").value,
    });
    nodes = data.nodes ?? []; // engine-parsed zero rates (decimal)
    renderZeroChart();
    renderDfChart(data.points ?? []);
    return true;
  } catch (error) {
    // Engine parse/validation message verbatim, with row coordinates (§12a).
    nodes = [];
    lastCurveText = "";
    showError(error.message ?? "request failed");
    clearChildren(document.getElementById("cv-zero-chart"));
    clearChildren(document.getElementById("cv-df-chart"));
    return false;
  }
}

/** Zero curve: the engine's parsed nodes as a line with markers on them. */
function renderZeroChart() {
  const box = document.getElementById("cv-zero-chart");
  if (nodes.length === 0) { clearChildren(box); return; }
  lineChart(box, {
    title: "Zero curve",
    desc: `Engine-parsed zero rates at ${nodes.length} nodes.`,
    xLabel: "tenor (years)",
    yLabel: "zero rate",
    series: [{ name: "zero rate", points: nodes.map((n) => ({ x: n.tenor_years, y: n.zero_rate })) }],
    nodes: nodes.map((n) => n.tenor_years), // node markers on the first series
  });
}

/** Discount factors: exactly what ZeroCurve.df returns at the evaluation tenors. */
function renderDfChart(points) {
  const box = document.getElementById("cv-df-chart");
  if (points.length === 0) { clearChildren(box); return; }
  lineChart(box, {
    title: "Discount factors",
    desc: `Engine discount factors at ${points.length} evaluation tenors.`,
    xLabel: "tenor (years)",
    yLabel: "discount factor",
    series: [{ name: "DF", points: points.map((p) => ({ x: p.tenor_years, y: p.discount_factor })) }],
  });
}

/** §13c: grouped bars of amount vs present value -- sum(pv) == dirty. */
function renderFlowChart(flows) {
  const box = document.getElementById("cv-flow-chart");
  clearChildren(box);
  if (!Array.isArray(flows) || flows.length === 0) return;
  groupedBars(box, {
    title: "Bond on curve: cash flows",
    desc: `${flows.length} flows -- amount vs present value (sum of pv = dirty).`,
    yLabel: "amount",
    groups: flows.map((flow) => ({
      label: flow.date,
      values: [
        { name: "amount", value: flow.amount },
        { name: "present value", value: flow.pv },
      ],
    })),
  });
}

function specWithCurve() {
  const text = document.getElementById("cv-text").value;
  if (text.trim() === "") throw new Error("paste or upload curve text first");
  // H4: raw text + format -- the engine parses (§12a); never both, never parsed here.
  return { ...collectSpec(document.getElementById("cv-form")),
           curve_text: text, curve_format: curveFormat(text) };
}

async function onPrice() {
  showError("");
  try {
    const payload = await postJSON("/api/curve-price", specWithCurve());
    lastPayload = payload;
    renderPrice(document.getElementById("cv-out"), payload);
    renderFlowChart(payload.curve_flows ?? []);
  } catch (error) {
    showError(error.message ?? "request failed");
  }
}

async function onZSpread() {
  showError("");
  try {
    const target = document.getElementById("cv-target").value;
    const body = { ...specWithCurve(), target_dirty: Number(target) };
    const payload = await postJSON("/api/z-spread", body);
    lastPayload = payload;
    renderZSpread(document.getElementById("cv-out"), payload);
  } catch (error) {
    showError(error.message ?? "request failed");
  }
}

async function onCorpus() {
  showError("");
  const text = document.getElementById("cv-text").value;
  if (text.trim() === "") {
    showError("paste or upload curve text first"); // same guard as specWithCurve
    return;
  }
  // The overlay charts plot the engine's parse of THIS text: make sure a plot
  // exists and matches before the corpus run (extra request only when the
  // textarea changed since the last plot).
  if (lastCurveText !== text || nodes.length === 0) {
    const plotted = await plotFromText(text);
    if (!plotted) return; // server message already shown verbatim
  }
  runCorpus({
    curve_text: text,
    curve_format: curveFormat(text),
    interp: document.getElementById("cv-interp").value,
    nodes, // engine-parsed zero rates for the overlay/base line
    container: document.getElementById("cv-out"),
    analytics: document.getElementById("cv-analytics"),
    button: document.getElementById("cv-corpus"),
    onError: showError,
    onPayload: (data) => { lastPayload = data; }, // Copy JSON (§6)
  });
}

async function onCopy() {
  try {
    const payload = lastPayload ?? specWithCurve();
    await navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
  } catch (error) {
    showError(error.message ?? "clipboard unavailable");
  }
}

// Plot curve button: plot whatever the textarea currently holds.
async function onPlot() {
  await plotFromText(document.getElementById("cv-text").value);
}

/** H4/F3: the sample button GETs /api/sample-curve ({format, content},
 *  routes_corpus.py) -- never a hardcoded copy -- then plots the text. */
async function onLoadSample() {
  try {
    const data = await getJSON("/api/sample-curve");
    const text = data.content ?? "";
    document.getElementById("cv-text").value = text;
    plotFromText(text);
  } catch (error) {
    showError(error.message ?? "could not load the sample curve");
  }
}

async function onFileChange(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    document.getElementById("cv-text").value = await file.text();
    plotFromText(document.getElementById("cv-text").value);
  } catch (error) {
    showError(error.message ?? "could not read file");
  }
}