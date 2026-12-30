/**
 * Corpus feature for the Curves view (WEBAPP.md §6.5 + §12b/§13a + PHASE H4):
 * "Price corpus on this curve" POSTs /api/curve-price-batch with the RAW curve
 * text (curve_text + curve_format -- never client-parsed, H4) plus the
 * state.js corpus source {n, seed, amortizing_share} (defaults 1000/12345/0.0),
 * captured at action time so every page of one run prices the same curve.
 *
 * H4 rendering, split across two containers:
 *   - analytics (#cv-analytics): summary cards (count, priced, failures,
 *     Z mean/median/min/max in bp, price-diff stats, corpus SHA-256), a
 *     Z-spread histogram (bps, server bins), a Z-spread-vs-maturity scatter,
 *     a "Bonds against the zero curve" scatter (the engine-parsed zero curve
 *     as the overlay line) and a 3D scatter (x maturity years, y ytm_eff %,
 *     z Z-spread bp, the zero curve as a base-plane polyline) with a
 *     colour-by select (day count / type / frequency).  Clicking any dot
 *     selects that bond through state.js (setBond): the full row when the
 *     current page carries it, else the series arrays' partial spec.
 *   - results (#cv-out): the maturity-bucket table and the paged table
 *     (PAGE_SIZE = 50) with id, curve dirty, yield-priced dirty and their
 *     difference at full precision, plus a "Use" button per row (batch.js
 *     precedent: state.js imported directly).  Paging is server-side offset.
 *
 * The response shape is pinned by tests/web/test_corpus_endpoints.py (F1) and
 * tests/web/test_chart_data.py (§12b/§13a); this module renders it -- no
 * financial math, no innerHTML (§0/§5).
 */
import { postJSON } from "./api.js";
import { buildTable, clearChildren, el, fmt, formatBps } from "./format.js";
import { getCorpusSource, setBond } from "./state.js";
import { histogramChart } from "./charts/bars.js";
import { scatterChart } from "./charts/scatter.js";
import { scatter3dChart } from "./charts/scatter3d.js";

export const PAGE_SIZE = 50; // F3 decision: 50 rows per page

const ROW_HEADERS = ["id", "curve dirty", "yield-priced dirty", "difference", ""];

/** H4: the 3D scatter's colour-by select options (value -> label). */
const COLOR_BY = [["day_count", "Day count"], ["type", "Type"], ["frequency", "Frequency"]];

let loading = false;    // an action or a page request is pending (§6)
let pagerButtons = [];  // the last-rendered pager's buttons
let active = null;      // captured request context of the corpus run
let lastData = null;    // last response: selection lookups + 3D redraws
let zeroNodes = [];     // engine-parsed zero rates for overlay/base line
let chartHandles = [];  // {update}/{destroy} handles of the analytics charts
let scatter3dHandle = null; // 3D scatter handle (colour-by redraws in place)
let colorBy = "day_count";   // current colour-by value

/**
 * Run one corpus action: capture the state.js source NOW, request the first
 * page, then render analytics + results.  `action` carries {curve_text,
 * curve_format, interp, nodes, container, analytics, button, onError,
 * onPayload} captured by curves.js at click time.
 */
export async function runCorpus(action) {
  if (loading) return;
  loading = true;
  action.button.disabled = true;
  zeroNodes = Array.isArray(action.nodes) ? action.nodes : [];
  lastData = null;
  scatter3dHandle = null;
  // Capture the corpus source NOW (§6.5): every page of one run prices the
  // same synthetic corpus -- state.js is the single source of n/seed/share.
  active = {
    curve_text: action.curve_text,
    curve_format: action.curve_format,
    interp: action.interp,
    ...getCorpusSource(),
    nodes: zeroNodes,
    container: action.container,
    analytics: action.analytics,
    button: action.button,
    onError: action.onError,
    onPayload: action.onPayload,
  };
  try {
    const data = await fetchPage(0);
    if (data) renderResults(active.container, data); // analytics rendered at offset 0
  } catch (error) {
    active.onError(error.message ?? "corpus request failed");
  } finally {
    loading = false;
    active.button.disabled = false;
  }
}

async function fetchPage(offset) {
  try {
    const data = await postJSON("/api/curve-price-batch", {
      curve_text: active.curve_text,
      curve_format: active.curve_format,
      interp: active.interp,
      n: active.n,
      seed: active.seed,
      amortizing_share: active.amortizing_share,
      offset,
      limit: PAGE_SIZE,
    });
    lastData = data;
    if (typeof active.onPayload === "function") active.onPayload(data);
    if (offset === 0) renderAnalytics(active.analytics, data);
    return data;
  } catch (error) {
    active.onError(error.message ?? "corpus request failed");
    return null;
  }
}

/** §12b/§13a: summary cards + the four analytics charts into #cv-analytics. */
function renderAnalytics(container, data) {
  destroyCharts();
  clearChildren(container);
  container.hidden = false;
  const summary = data.summary ?? {};
  const zs = summary.z_spread ?? {};
  const diff = summary.price_diff ?? {};
  container.appendChild(el("h3", { class: "chart-title" }, "Corpus analytics on this curve"));
  container.appendChild(statGrid([
    ["Bonds", fmt(summary.count)],
    ["Priced", fmt(zs.ok)],
    ["Failed", fmt(zs.failed)],
    ["Z mean", bps(zs.mean)],
    ["Z median", bps(zs.median)],
    ["Z min", bps(zs.min)],
    ["Z max", bps(zs.max)],
    ["Diff mean", fmt(diff.mean)],
    ["Diff median", fmt(diff.median)],
    ["Diff min", fmt(diff.min)],
    ["Diff max", fmt(diff.max)],
    ["Corpus SHA-256", fmt(summary.sha256)],
  ]));
  const series = data.series ?? {};
  const ids = series.id ?? [];
  const hist = data.histogram;
  if (hist && Array.isArray(hist.counts) && hist.counts.length > 0) {
    const box = el("div", { class: "chart-box" });
    container.appendChild(box);
    chartHandles.push(histogramChart(box, {
      title: "Z-spread distribution",
      desc: `${hist.counts.reduce((a, b) => a + b, 0)} bonds across ${hist.counts.length} equal-width bins.`,
      xLabel: "Z-spread (bp)",
      yLabel: "bonds",
      edges: hist.edges,
      counts: hist.counts,
      xFormat: "bps",
    }));
  }
  if (ids.length > 0) {
    // Z-spread vs maturity -- dot clicks select the bond (id rides on points).
    const zsBox = el("div", { class: "chart-box" });
    container.appendChild(zsBox);
    chartHandles.push(scatterChart(zsBox, {
      title: "Z-spread vs maturity",
      desc: "Every priced bond: maturity in years against its Z-spread.",
      xLabel: "maturity (years)",
      yLabel: "Z-spread",
      yFormat: "bps",
      points: ids.map((id, i) => ({ x: series.maturity_years[i], y: series.z_spread[i], id })),
      onPointClick: selectBond,
    }));
    // Bonds against the zero curve -- the engine's parse overlays as a line.
    const overlayBox = el("div", { class: "chart-box" });
    container.appendChild(overlayBox);
    chartHandles.push(scatterChart(overlayBox, {
      title: "Bonds against the zero curve",
      desc: "Each bond at maturity vs its effective yield; the engine's zero curve overlays.",
      xLabel: "maturity (years)",
      yLabel: "ytm_eff",
      yFormat: "percent",
      points: ids.map((id, i) => ({ x: series.maturity_years[i], y: series.ytm_eff[i], id })),
      line: zeroNodes.map((n) => ({ x: n.tenor_years, y: n.zero_rate })),
      onPointClick: selectBond,
    }));
    // 3D scatter with the colour-by select; the zero curve rides the base plane.
    container.appendChild(colorByControls());
    const box3d = el("div", { class: "chart-box chart-box-3d" });
    container.appendChild(box3d);
    scatter3dHandle = scatter3dChart(box3d, threeDSpec(series, ids));
    chartHandles.push(scatter3dHandle);
  }
}

function threeDSpec(series, ids) {
  return {
    title: "Corpus 3D: maturity · yield · Z-spread",
    desc: "x maturity (years), y ytm_eff, z Z-spread; the zero curve rides the base plane.",
    xLabel: "maturity (years)",
    yLabel: "ytm_eff",
    zLabel: "Z-spread",
    yFormat: "percent",
    zFormat: "bps",
    points: threeDPoints(series, ids),
    baseLine: zeroNodes.map((n) => ({ x: n.tenor_years, y: n.zero_rate })),
    onPointClick: selectBond,
  };
}

function threeDPoints(series, ids) {
  return ids.map((id, i) => ({
    x: series.maturity_years[i],
    y: series.ytm_eff[i],
    z: series.z_spread[i],
    category: String(categoryValue(series, i)),
    id,
  }));
}

function categoryValue(series, i) {
  const value = colorBy === "frequency" ? series.frequency?.[i]
    : colorBy === "type" ? series.type?.[i]
    : series.day_count?.[i];
  return value ?? "?";
}

/** The colour-by select; changing it redraws the 3D scatter in place. */
function colorByControls() {
  const label = el("label", { class: "chart-select-label" }, "Colour by");
  const select = el("select", { class: "chart-colorby" });
  for (const [value, text] of COLOR_BY) {
    select.appendChild(el("option", { value }, text));
  }
  select.value = colorBy;
  select.addEventListener("change", () => {
    colorBy = select.value;
    if (scatter3dHandle && lastData) {
      const series = lastData.series ?? {};
      scatter3dHandle.update(threeDSpec(series, series.id ?? []));
    }
  });
  label.appendChild(select);
  return label;
}

function statGrid(pairs) {
  const grid = el("div", { class: "stat-grid" });
  for (const [label, value] of pairs) {
    grid.appendChild(el("div", { class: "stat-card" },
      el("span", { class: "stat-label" }, label),
      el("span", { class: "stat-value" }, value)));
  }
  return grid;
}

/** bp display via formatBps (§14); null/undefined renders "—". */
function bps(value) {
  return value === null || value === undefined ? "—" : formatBps(value);
}

function destroyCharts() {
  for (const handle of chartHandles) {
    if (handle && typeof handle.destroy === "function") handle.destroy();
  }
  chartHandles = [];
  scatter3dHandle = null;
}

/** Dot click -> select the bond through state.js (H4).  The full row when the
 *  current page carries it; else the partial spec built from the series arrays
 *  (the picker tolerates a partial spec -- setBond validates nothing and the
 *  form only reads the fields it has). */
function selectBond(point) {
  if (!lastData || !point || point.id === undefined) return;
  const row = (lastData.rows ?? []).find((r) => r.status === "ok" && r.id === point.id);
  if (row) { setBond(row); return; } // self-contained spec (F1 contract)
  const series = lastData.series ?? {};
  const k = (series.id ?? []).indexOf(point.id);
  if (k < 0) return;
  setBond({
    id: point.id,
    face: series.face?.[k],
    coupon_rate: series.coupon_rate?.[k],
    frequency: series.frequency?.[k],
    day_count: series.day_count?.[k],
    type: series.type?.[k],
  });
}

function dirtyText(value) {
  return value === null || value === undefined ? "" : String(value);
}

/** §6.5 results: bucket table + paged table with a Use button per row. */
function renderResults(container, data) {
  clearChildren(container);
  container.appendChild(el("h3", {}, "Corpus priced on this curve"));
  const buckets = data.buckets ?? [];
  if (buckets.length > 0) {
    container.appendChild(buildTable("Z-spread by maturity bucket",
      ["range", "count", "mean", "median", "min", "max"],
      buckets.map((b) => [b.range, b.count, b.mean, b.median, b.min, b.max]),
      new Set([1, 2, 3, 4, 5])));
  }
  const wrap = el("div", { class: "table-wrap" });
  const table = el("table", { class: "data" });
  const head = el("tr");
  ROW_HEADERS.forEach((header, index) => {
    head.appendChild(el("th", index < 4 ? { class: "num" } : {}, header));
  });
  table.appendChild(el("thead", {}, head));
  const body = el("tbody");
  for (const row of data.rows ?? []) {
    const tr = el("tr");
    if (row.status === "ok") {
      tr.appendChild(el("td", { class: "num" }, row.id));
      tr.appendChild(el("td", { class: "num" }, dirtyText(row.curve_dirty)));
      tr.appendChild(el("td", { class: "num" }, dirtyText(row.yield_price_dirty)));
      tr.appendChild(el("td", { class: "num" }, dirtyText(row.price_diff)));
      const use = el("button", { class: "use", type: "button" }, "Use");
      use.addEventListener("click", () => setBond(row)); // batch.js precedent
      tr.appendChild(el("td", {}, use));
    } else {
      tr.appendChild(el("td", { class: "num" }, row.id));
      const failed = el("td", { colspan: "4" }, `failed: ${row.error?.message ?? "error"}`);
      tr.appendChild(failed);
    }
    body.appendChild(tr);
  }
  table.appendChild(body);
  wrap.appendChild(table);
  container.appendChild(wrap);
  renderPager(container, data);
}

function renderPager(container, data) {
  clearChildren(pagerButtons); // drop listeners of the previous pager
  const offset = data.offset ?? 0;
  const total = data.total ?? 0;
  const prevDisabled = loading || offset <= 0;
  const nextDisabled = loading || offset + PAGE_SIZE >= total;
  const info = el("span", {}, `showing ${offset + 1}-${Math.min(offset + PAGE_SIZE, total)} of ${total}`);
  const prev = el("button", { type: "button", disabled: String(prevDisabled) }, "Previous");
  const next = el("button", { type: "button", disabled: String(nextDisabled) }, "Next");
  prev.addEventListener("click", () => go(offset - PAGE_SIZE));
  next.addEventListener("click", () => go(offset + PAGE_SIZE));
  pagerButtons = [prev, next];
  container.appendChild(el("div", { class: "pager" }, prev, next, info));
}

/** Server-side offset paging; the captured context keeps one run stable. */
async function go(offset) {
  if (loading || !active) return;
  loading = true;
  active.button.disabled = true;
  try {
    const data = await fetchPage(offset);
    if (data) renderResults(active.container, data);
  } finally {
    loading = false;
    active.button.disabled = false;
  }
}