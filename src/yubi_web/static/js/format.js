/**
 * DOM and display helpers (WEBAPP.md sections 5, 6 and 14).
 *
 * Every text insertion goes through textContent -- no innerHTML anywhere in
 * the frontend, so API values and user text (a bond id can contain anything,
 * e.g. "<script>...") are inert data, never markup.  Numbers are displayed
 * EXACTLY as the API returned them (String round-trip); fmtFixed is display
 * formatting only (H5a: chart axis ticks, marker labels and the Pricer
 * result block, which keeps the exact value in each element's title
 * attribute); the section-14 percent/bps label formatters label charts.
 * Formatting never recomputes a financial value (section 0 rule 6: the
 * frontend does no financial math).
 */

export function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, String(value));
  }
  let text = "";
  for (const child of children) {
    if (child === null || child === undefined) continue;
    if (typeof child === "object" && typeof child.appendChild === "function") {
      node.appendChild(child);
    } else {
      text += String(child);
    }
  }
  if (text !== "") node.textContent = text;
  return node;
}

/** Exact display of an API value: strings verbatim, numbers via String(). */
export function fmt(value) {
  if (value === null || value === undefined) return "—";
  return String(value);
}

/** Fixed decimals -- display labels (chart axis ticks, marker labels) and
 * the H5a Pricer result block, where every formatted element carries the
 * exact API value in its title attribute (Copy JSON stays untouched). */
export function fmtFixed(value, decimals = 2) {
  return Number(value).toFixed(decimals);
}

/**
 * Axis-label date formatter (H5a, locale-free): ISO "YYYY-MM-DD" -> "YYYY-MM".
 * A plain string slice -- no Date parsing, no Intl (CONVENTIONS section 3:
 * the JS side never parses or re-derives engine dates).
 */
export function formatYearMonth(isoDate) {
  return String(isoDate).slice(0, 7);
}

/**
 * Section 14 display formatting: percent is x100, bps is x10,000.  Pure
 * string maths with no DOM access, so the node tests pin the exact labels:
 * formatPercent(0.0325) === "3.250" and formatBps(0.0025) === "25.0".
 * Unit suffixes belong to the caller; this never recomputes a financial
 * value (section 0 rule 6).
 */
export function formatPercent(value, decimals = 3) {
  return Number(value * 100).toFixed(decimals);
}

/** Basis-points label (x10,000): formatBps(0.0025) === "25.0". */
export function formatBps(value, decimals = 1) {
  return Number(value * 10000).toFixed(decimals);
}

/** [label, value] pairs -> a <dl>; values rendered as text through el(). */
export function kvRows(pairs) {
  const dl = el("dl", { class: "kv" });
  for (const [label, value] of pairs) {
    dl.appendChild(el("dt", {}, label));
    dl.appendChild(el("dd", {}, fmt(value)));
  }
  return dl;
}

/**
 * A captioned table built entirely from createElement/textContent.
 * numericColumns: 0-based indices rendered right-aligned tabular (§6).
 * Wrapped in .table-wrap so wide tables scroll on narrow screens (380 px).
 */
export function buildTable(caption, headers, rows, numericColumns = new Set()) {
  const table = el("table", { class: "data" });
  table.appendChild(el("caption", {}, caption));
  const headRow = el("tr");
  headers.forEach((header, index) => {
    headRow.appendChild(el("th", { class: numericColumns.has(index) ? "num" : "" }, header));
  });
  const thead = el("thead");
  thead.appendChild(headRow);
  table.appendChild(thead);
  const body = el("tbody");
  rows.forEach((row) => {
    const tr = el("tr");
    row.forEach((cell, index) => {
      tr.appendChild(el("td", { class: numericColumns.has(index) ? "num" : "" }, fmt(cell)));
    });
    body.appendChild(tr);
  });
  table.appendChild(body);
  const wrap = el("div", { class: "table-wrap" });
  wrap.appendChild(table);
  return wrap;
}

export function clearChildren(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

/** Fill a <select> from a registry list; set defaultValue when present. */
export function fillSelect(id, values, defaultValue = null) {
  const select = document.getElementById(id);
  clearChildren(select);
  for (const value of values) {
    select.appendChild(el("option", { value: String(value) }, String(value)));
  }
  if (defaultValue !== null && values.map(String).includes(defaultValue)) {
    select.value = defaultValue;
  }
}